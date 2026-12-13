CREATE TABLE IF NOT EXISTS `#__workpage_imports` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `source_hash` CHAR(64) NOT NULL,
  `title` VARCHAR(200) NOT NULL,
  `body` MEDIUMTEXT NOT NULL,
  `article_id` INT UNSIGNED DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `workpage_source` (`source_hash`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
