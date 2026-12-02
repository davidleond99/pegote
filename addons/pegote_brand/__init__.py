from odoo.tools import pdf as odoo_pdf

from . import brand_defaults, controllers, models

PDF_METADATA = {"/Creator": "Pegote Art", "/Producer": "Pegote Art"}


def _patch_pdf_metadata():
    """Los PDF generados por Odoo llevan /Creator y /Producer = "Odoo" (odoo.tools.pdf).

    No hay parámetro para cambiarlo: se sustituye el método de escritura de
    `BrandedFileWriter` (la clase que usa todo Odoo como `PdfFileWriter`).
    """
    writer = odoo_pdf.BrandedFileWriter
    base = writer.__mro__[1]
    if hasattr(base, "write_stream"):

        def write_stream(self, *args, **kwargs):
            self.add_metadata(PDF_METADATA)
            return base.write_stream(self, *args, **kwargs)

        writer.write_stream = write_stream
    else:

        def write(self, *args, **kwargs):
            self.addMetadata(PDF_METADATA)
            return base.write(self, *args, **kwargs)

        writer.write = write


_patch_pdf_metadata()
