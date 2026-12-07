FROM mediawiki:1.47.0

USER root

RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq-dev \
 && docker-php-ext-install pgsql \
 && rm -rf /var/lib/apt/lists/*

COPY apache.conf /etc/apache2/conf-available/project-wiki.conf
COPY LocalSettings.append.php /opt/project-wiki/LocalSettings.append.php
COPY --chmod=0755 entrypoint.sh /usr/local/bin/project-wiki-entrypoint

RUN a2enconf project-wiki

ENTRYPOINT ["project-wiki-entrypoint"]
CMD ["apache2-foreground"]
