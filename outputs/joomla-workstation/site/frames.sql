CREATE TABLE IF NOT EXISTS `#__workpage_frames` (
  `article_id` INT UNSIGNED NOT NULL,
  `menu_id` INT UNSIGNED NOT NULL,
  `revision` INT UNSIGNED NOT NULL,
  `layout` MEDIUMTEXT NOT NULL,
  PRIMARY KEY (`menu_id`, `article_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
