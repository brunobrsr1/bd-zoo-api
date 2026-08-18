#!/usr/bin/python3
# Projeto de Bases de Dados 25/26 - Zoo (Parte II - Desenvolvimento de Aplicacao)
"""Zoo API.

Prototipo de RESTful web service para venda de bilhetes e votacao nos recintos,
com acesso programatico a base de dados 'zoo'. Devolve respostas em JSON.

Endpoints:
  GET           /zona/<zona>/                       Recintos da zona, com as especies
                                                    de cada recinto e o numero de animais.
  POST | PUT    /recinto/<recinto>/voto/<bilhete>/  Assinala o voto do bilhete no recinto.
  POST | PUT    /venda/                             Executa uma venda de um ou mais bilhetes.

Seguranca:
  * Todas as consultas sao parametrizadas (placeholders %(nome)s) - sem injecao de SQL.
  * As escritas multi-instrucao sao encapsuladas em transacoes ACID (conn.transaction()).
"""
import os
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from logging.config import dictConfig

import psycopg
from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from psycopg.rows import dict_row, namedtuple_row
from psycopg_pool import ConnectionPool

# Use a variavel de ambiente DATABASE_URL se existir, caso contrario use este valor.
# Formato: postgres://username:password@hostname/database_name
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://app:app@postgres/app")

dictConfig(
    {
        "version": 1,
        "formatters": {
            "default": {
                "format": "[%(asctime)s] %(levelname)s in %(module)s:%(lineno)s - %(funcName)20s(): %(message)s",
            }
        },
        "handlers": {
            "wsgi": {
                "class": "logging.StreamHandler",
                "stream": "ext://flask.logging.wsgi_errors_stream",
                "formatter": "default",
            }
        },
        "root": {"level": "INFO", "handlers": ["wsgi"]},
    }
)

RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

app = Flask(__name__)
app.config.from_prefixed_env()
log = app.logger

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["2000 per hour"],
    storage_uri=RATELIMIT_STORAGE_URI,
)

pool = ConnectionPool(
    conninfo=DATABASE_URL,
    kwargs={
        "autocommit": True,
        "row_factory": namedtuple_row,
    },
    min_size=4,
    max_size=10,
    open=True,
    name="postgres_pool",
    timeout=5,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
NIF_RE = re.compile(r"^[0-9]{9}$")


def error(message, status_code):
    """Resposta de erro uniforme em JSON."""
    return jsonify({"message": message, "status": "error"}), status_code


def parse_int(value):
    """Converte um parametro para int; devolve None se nao for um inteiro."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_desconto(value):
    """Valida um desconto (percentagem em [0, 100]); devolve Decimal ou None."""
    try:
        desconto = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if desconto < 0 or desconto > 100:
        return None
    return desconto


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.route("/zona/<zona>/", methods=("GET",))
@app.route("/zona/<zona>", methods=("GET",))
def zona_index(zona):
    """Lista os recintos de uma zona, com as especies e o numero de animais de cada uma."""

    id_zona = parse_int(zona)
    if id_zona is None:
        return error("A zona tem de ser um numero inteiro.", 400)

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # A zona existe?
            zona_existe = cur.execute(
                """
                SELECT 1
                FROM zona
                WHERE id_zona = %(id_zona)s;
                """,
                {"id_zona": id_zona},
            ).fetchone()

            if zona_existe is None:
                return error("Zona inexistente.", 404)

            # Recintos da zona, cada um com a lista (JSON) das especies nele
            # contidas e o numero de animais de cada uma. O JSON aninhado e
            # montado pela base de dados (json_agg), pelo que e devolvido
            # diretamente, sem formatacao em Python. O LEFT JOIN inclui os
            # recintos sem animais (especies = []).
            recintos = cur.execute(
                """
                SELECT r.id_recinto,
                       COALESCE(
                         json_agg(
                           json_build_object(
                             'nome_cientifico', sub.nome_cientifico,
                             'nome_comum',      sub.nome_comum,
                             'num_animais',     sub.num_animais
                           ) ORDER BY sub.nome_cientifico
                         ) FILTER (WHERE sub.nome_cientifico IS NOT NULL),
                         '[]'::json
                       ) AS especies
                FROM recinto r
                LEFT JOIN (
                    SELECT a.id_recinto,
                           e.nome_cientifico,
                           e.nome_comum,
                           COUNT(*) AS num_animais
                    FROM animal a JOIN especie e USING (nome_cientifico)
                    GROUP BY a.id_recinto, e.nome_cientifico, e.nome_comum
                ) sub ON sub.id_recinto = r.id_recinto
                WHERE r.id_zona = %(id_zona)s
                GROUP BY r.id_recinto
                ORDER BY r.id_recinto;
                """,
                {"id_zona": id_zona},
            ).fetchall()
            log.debug(f"Found {cur.rowcount} rows.")

    return jsonify(recintos), 200


@app.route("/recinto/<recinto>/voto/<bilhete>/", methods=("POST", "PUT"))
@app.route("/recinto/<recinto>/voto/<bilhete>", methods=("POST", "PUT"))
def recinto_voto_save(recinto, bilhete):
    """Assinala o voto de um bilhete num recinto (escrita transacional)."""

    id_recinto = parse_int(recinto)
    id_bilhete = parse_int(bilhete)
    if id_recinto is None or id_bilhete is None:
        return error("O recinto e o bilhete tem de ser numeros inteiros.", 400)

    with pool.connection() as conn:
        with conn.cursor(row_factory=namedtuple_row) as cur:
            with conn.transaction():
                # Bloqueia a linha do bilhete (FOR UPDATE) para serializar votos
                # concorrentes do mesmo bilhete e impedir um duplo incremento.
                bilhete_row = cur.execute(
                    """
                    SELECT votou
                    FROM bilhete
                    WHERE bid = %(id_bilhete)s
                    FOR UPDATE;
                    """,
                    {"id_bilhete": id_bilhete},
                ).fetchone()

                if bilhete_row is None:
                    return error("Bilhete inexistente.", 404)

                recinto_row = cur.execute(
                    """
                    SELECT id_zona
                    FROM recinto
                    WHERE id_recinto = %(id_recinto)s;
                    """,
                    {"id_recinto": id_recinto},
                ).fetchone()

                if recinto_row is None:
                    return error("Recinto inexistente.", 404)

                if bilhete_row.votou:
                    return error("O bilhete ja tinha votado.", 409)

                tem_acesso = cur.execute(
                    """
                    SELECT 1
                    FROM acesso
                    WHERE bid = %(id_bilhete)s
                      AND id_zona = %(id_zona)s;
                    """,
                    {"id_bilhete": id_bilhete, "id_zona": recinto_row.id_zona},
                ).fetchone()

                if tem_acesso is None:
                    return error(
                        "O bilhete nao tem acesso a zona deste recinto.", 403
                    )

                cur.execute(
                    """
                    UPDATE bilhete
                    SET votou = TRUE
                    WHERE bid = %(id_bilhete)s;
                    """,
                    {"id_bilhete": id_bilhete},
                )
                cur.execute(
                    """
                    UPDATE recinto
                    SET votos = votos + 1
                    WHERE id_recinto = %(id_recinto)s;
                    """,
                    {"id_recinto": id_recinto},
                )
                log.debug(f"Bilhete {id_bilhete} votou no recinto {id_recinto}.")

    return jsonify({"message": "Voto registado com sucesso.", "status": "success"}), 200


@app.route("/venda/", methods=("POST", "PUT"))
@app.route("/venda", methods=("POST", "PUT"))
def venda_save():
    """Executa uma venda de um ou mais bilhetes (escrita transacional).

    INPUT (JSON no corpo):
        {
          "nif": "123456789",          # opcional (9 digitos)
          "desconto": 50.00,           # opcional, percentagem global (default por bilhete)
          "bilhetes": [                # obrigatorio, >= 1 bilhete
            [1, 2, 3],                 # bilhete = lista de zonas de acesso
            {"zonas": [2, 4], "desconto": 25.0}   # ou objeto, com override de desconto
          ]
        }
    OUTPUT: preco total da venda + lista de bilhetes (numero e preco de cada um).
    """

    payload = request.get_json(force=True, silent=True)
    if not isinstance(payload, dict):
        return error("O corpo do pedido tem de ser um objeto JSON.", 400)

    # --- NIF do cliente (opcional) ---
    nif = payload.get("nif")
    if nif is not None:
        nif = str(nif)
        if not NIF_RE.match(nif):
            return error("O NIF tem de ter exatamente 9 digitos.", 400)

    # --- Desconto global da venda (opcional) ---
    desconto_global = Decimal("0")
    if payload.get("desconto") is not None:
        desconto_global = parse_desconto(payload["desconto"])
        if desconto_global is None:
            return error("O desconto tem de ser um numero entre 0 e 100.", 400)

    # --- Lista de bilhetes (obrigatoria) ---
    bilhetes_in = payload.get("bilhetes")
    if not isinstance(bilhetes_in, list) or len(bilhetes_in) == 0:
        return error("E necessaria uma lista nao vazia de bilhetes.", 400)

    # Normaliza cada bilhete para {"zonas": [int, ...], "desconto": Decimal}.
    bilhetes = []
    zonas_pedidas = set()
    for i, item in enumerate(bilhetes_in):
        if isinstance(item, list):
            zonas_in, desconto_in = item, None
        elif isinstance(item, dict):
            zonas_in, desconto_in = item.get("zonas"), item.get("desconto")
        else:
            return error(
                f"O bilhete {i} tem de ser uma lista de zonas ou um objeto com 'zonas'.",
                400,
            )

        if not isinstance(zonas_in, list) or len(zonas_in) == 0:
            return error(
                f"O bilhete {i} tem de ter acesso a pelo menos uma zona.", 400
            )

        zonas = []
        for z in zonas_in:
            id_zona = parse_int(z)
            if id_zona is None:
                return error(f"O bilhete {i} tem uma zona invalida: {z!r}.", 400)
            if id_zona not in zonas:  # ignora zonas repetidas no mesmo bilhete
                zonas.append(id_zona)
                zonas_pedidas.add(id_zona)

        if desconto_in is not None:
            desconto = parse_desconto(desconto_in)
            if desconto is None:
                return error(
                    f"O desconto do bilhete {i} tem de ser um numero entre 0 e 100.",
                    400,
                )
        else:
            desconto = desconto_global

        bilhetes.append({"zonas": zonas, "desconto": desconto})

    try:
        with pool.connection() as conn:
            with conn.cursor(row_factory=namedtuple_row) as cur:
                with conn.transaction():
                    # Precos das zonas pedidas; valida que todas existem.
                    precos_rows = cur.execute(
                        """
                        SELECT id_zona, preco
                        FROM zona
                        WHERE id_zona = ANY(%(zonas)s);
                        """,
                        {"zonas": list(zonas_pedidas)},
                    ).fetchall()
                    precos = {row.id_zona: row.preco for row in precos_rows}

                    em_falta = sorted(zonas_pedidas - set(precos))
                    if em_falta:
                        return error(f"Zona(s) inexistente(s): {em_falta}.", 400)

                    # Cria a venda.
                    venda = cur.execute(
                        """
                        INSERT INTO venda (data_hora, nif_cliente)
                        VALUES (now(), %(nif)s)
                        RETURNING no_venda;
                        """,
                        {"nif": nif},
                    ).fetchone()
                    no_venda = venda.no_venda

                    resultado_bilhetes = []
                    total = Decimal("0")
                    for b in bilhetes:
                        bilhete = cur.execute(
                            """
                            INSERT INTO bilhete (desconto, no_venda)
                            VALUES (%(desconto)s, %(no_venda)s)
                            RETURNING bid;
                            """,
                            {"desconto": b["desconto"], "no_venda": no_venda},
                        ).fetchone()
                        bid = bilhete.bid

                        cur.executemany(
                            """
                            INSERT INTO acesso (bid, id_zona)
                            VALUES (%(bid)s, %(id_zona)s);
                            """,
                            [{"bid": bid, "id_zona": z} for z in b["zonas"]],
                        )

                        soma = sum((precos[z] for z in b["zonas"]), Decimal("0"))
                        preco = (
                            soma * (Decimal("1") - b["desconto"] / Decimal("100"))
                        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        total += preco
                        resultado_bilhetes.append({"bid": bid, "preco": preco})

                    log.debug(
                        f"Venda {no_venda} com {len(resultado_bilhetes)} bilhetes."
                    )
    except psycopg.Error as exc:
        # Rede de seguranca: violacoes de constraint/trigger (ex.: RI-4) => erro do cliente.
        # A transacao ja fez rollback automatico.
        log.warning(f"Erro de base de dados na venda: {exc}")
        return error("Nao foi possivel concluir a venda (dados inconsistentes).", 400)

    return jsonify({"total": total, "bilhetes": resultado_bilhetes}), 201


@app.route("/ping", methods=("GET",))
@limiter.exempt
def ping():
    log.debug("ping!")
    return jsonify({"message": "pong!", "status": "success"})


if __name__ == "__main__":
    app.run()
