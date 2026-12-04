"""TP-Link Omada controller adapter — ARCHITECTURE ONLY. Makes no calls.

What is verified from official documentation (TP-Link support article
"How to Access and Use Open API in Omada Controller", document 139218):
an application created under Settings > Platform Integration > Open API
obtains an access token in Client Credentials mode with
POST /openapi/authorize/token?grant_type=client_credentials, sending the
Omada ID (omadacId), client_id and client_secret.

What is NOT verified, and why this stays COMING SOON: the data endpoints
(sites, devices, clients) differ between controller versions (v1 vs v2
paths), and TP-Link's own community reports "Controller ID not exist"
(-7131) failures on those calls with credentials that issue tokens fine.
The authoritative reference is the controller's own built-in API
document, which varies per installation. Rather than guess a request
shape and show a tenant fabricated or failing EAP data, every method
here raises ControllerNotAvailableError until it is built and verified
against a real controller.
"""

from app.network_controllers.base import (
    Availability,
    ControllerAccessPoint,
    ControllerCapability,
    ControllerClient,
    ControllerCredentials,
    ControllerNotAvailableError,
    ControllerSite,
)

_NOT_YET = (
    "TP-Link Omada integration is coming soon. No controller has been contacted."
)


class OmadaControllerAdapter:
    vendor = "tp_link_omada"
    availability = Availability.COMING_SOON
    # What the adapter WILL provide once verified — declared so the UI can
    # describe the integration honestly, never used to claim it works.
    capabilities = frozenset(
        {
            ControllerCapability.VERIFY,
            ControllerCapability.LIST_SITES,
            ControllerCapability.LIST_ACCESS_POINTS,
            ControllerCapability.AP_STATUS,
            ControllerCapability.LIST_CLIENTS,
        }
    )
    token_path = "/openapi/authorize/token"

    async def verify_controller(self, credentials: ControllerCredentials) -> bool:
        raise ControllerNotAvailableError(_NOT_YET)

    async def list_sites(self, credentials: ControllerCredentials) -> list[ControllerSite]:
        raise ControllerNotAvailableError(_NOT_YET)

    async def list_access_points(
        self, credentials: ControllerCredentials, *, site_id: str
    ) -> list[ControllerAccessPoint]:
        raise ControllerNotAvailableError(_NOT_YET)

    async def get_ap_status(
        self, credentials: ControllerCredentials, *, site_id: str, ap_id: str
    ) -> ControllerAccessPoint:
        raise ControllerNotAvailableError(_NOT_YET)

    async def list_clients(
        self, credentials: ControllerCredentials, *, site_id: str
    ) -> list[ControllerClient]:
        raise ControllerNotAvailableError(_NOT_YET)
