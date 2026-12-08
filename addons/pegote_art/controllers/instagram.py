from odoo import http
from odoo.http import request

from ..services import instagram


class InstagramWebhook(http.Controller):
    """Aviso de Meta (P4.2). Responde enseguida: el asistente contesta en el cron."""

    @http.route(
        "/pegote/instagram/webhook",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def verify(self):
        args = request.httprequest.args
        challenge = instagram.subscription_challenge(
            args.get("hub.mode"),
            args.get("hub.verify_token"),
            args.get("hub.challenge"),
        )
        if challenge is None:
            return request.make_response("", status=403)
        return request.make_response(challenge, headers=[("Content-Type", "text/plain; charset=utf-8")])

    @http.route(
        "/pegote/instagram/webhook",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def receive(self):
        raw = request.httprequest.get_data() or b""
        header = request.httprequest.headers.get("X-Hub-Signature-256", "")
        if not instagram.signature_ok(raw, header):
            return request.make_response("", status=403)
        instagram.accept(request.env, raw)
        return request.make_response("", status=200)
