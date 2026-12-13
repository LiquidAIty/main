FROM joomla:6.2.0-php8.4-apache
# Reuse Apache from the installed Joomla base. This entrypoint never installs a second CMS.
RUN a2enmod proxy proxy_http rewrite headers
COPY workspace.conf /etc/apache2/sites-available/000-default.conf
COPY pkg_projectsite.zip /opt/workspace/pkg_projectsite.zip
RUN apache2ctl -t
ENTRYPOINT ["apache2-foreground"]
