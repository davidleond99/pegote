# Imagen oficial como base: aporta Python, wkhtmltopdf y dependencias del sistema.
# El código que se ejecuta es el de vendor/odoo (19.0+e), montado en /opt/odoo.
FROM odoo:19.0

USER root
# Dependencias Python de Pegote que no trae la imagen (SDK de Claude para el asistente).
# --ignore-installed: no desinstala los paquetes de Debian (typing_extensions); los nuevos van a /usr/local.
COPY requirements-extra.txt /tmp/
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed -r /tmp/requirements-extra.txt

ENV PYTHONPATH=/opt/odoo
USER odoo

ENTRYPOINT ["python3", "/opt/odoo/setup/odoo"]
CMD ["-c", "/etc/odoo/odoo.conf"]
