INSERT INTO zona (categoria, continente, preco) VALUES
-- Zonas exclusivas por categoria
('Aves',       NULL, 12.50),
('Carnívoros', NULL, 15.00),
('Repteis',    NULL, 10.00),

-- Zonas exclusivas por continente
(NULL, 'África',    15.50),
(NULL, 'América',   16.00),
(NULL, 'Asia',      18.00),
(NULL, 'Austrália', 14.00),
(NULL, 'Europa',    14.50),

-- Zonas com categoria e continente - especialidade Primatas
('Primatas', 'África',  22.00),
('Primatas', 'América', 20.00);