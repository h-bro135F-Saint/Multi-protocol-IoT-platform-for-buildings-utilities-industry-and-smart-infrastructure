"""Talks to ChirpStack, the LoRaWAN network server, over its gRPC API.

Each platform customer gets its own ChirpStack tenant and application. Every "ensure" call can be repeated: it
updates what is there instead of failing, so a half-finished registration is repaired by trying again.
"""

from datetime import datetime
from functools import lru_cache
from pathlib import Path

import grpc
from chirpstack_api import api, common

from app.config import settings

TIMEOUT_S = 5


class NetworkUnavailable(Exception):
    """ChirpStack is not configured, cannot be reached, or refused the request."""


def _guard(call):
    def wrapped(*args, **kwargs):
        try:
            return call(*args, **kwargs)
        except grpc.RpcError as exc:
            raise NetworkUnavailable(f"{exc.code().name}: {exc.details()}") from exc
    return wrapped


class Network:
    def __init__(self, url: str, key: str, region: str, region_config: str):
        self.auth = [("authorization", f"Bearer {key}")]
        self.region, self.region_config = region, region_config
        channel = grpc.insecure_channel(url)
        self.tenants = api.TenantServiceStub(channel)
        self.applications = api.ApplicationServiceStub(channel)
        self.profiles = api.DeviceProfileServiceStub(channel)
        self.devices = api.DeviceServiceStub(channel)
        self.gateways = api.GatewayServiceStub(channel)

    def _call(self, method, request):
        return method(request, metadata=self.auth, timeout=TIMEOUT_S)

    def _exists(self, method, request) -> bool:
        try:
            self._call(method, request)
            return True
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return False
            raise

    def _named(self, method, request, name: str) -> str | None:
        return next((row.id for row in self._call(method, request).result if row.name == name), None)

    def _tenant(self, tenant_id: str) -> str:
        found = self._named(self.tenants.List, api.ListTenantsRequest(limit=100, search=tenant_id), tenant_id)
        return found or self._call(self.tenants.Create, api.CreateTenantRequest(
            tenant=api.Tenant(name=tenant_id, can_have_gateways=True, private_gateways_up=True,
                              private_gateways_down=True))).id

    def _application(self, tenant: str) -> str:
        found = self._named(self.applications.List,
                            api.ListApplicationsRequest(limit=100, tenant_id=tenant, search="platform"), "platform")
        return found or self._call(self.applications.Create, api.CreateApplicationRequest(
            application=api.Application(name="platform", tenant_id=tenant))).id

    def _profile(self, tenant: str, definition: dict) -> str:
        name = f"{definition['model']}-v{definition['version']}"
        found = self._named(self.profiles.List,
                            api.ListDeviceProfilesRequest(limit=100, tenant_id=tenant, search=name), name)
        return found or self._call(self.profiles.Create, api.CreateDeviceProfileRequest(
            device_profile=api.DeviceProfile(
                name=name, tenant_id=tenant, region=common.Region.Value(self.region),
                region_config_id=self.region_config, mac_version=common.MacVersion.LORAWAN_1_0_3,
                reg_params_revision=common.RegParamsRevision.RP002_1_0_3, adr_algorithm_id="default",
                supports_otaa=True, supports_class_c=definition.get("device_class") == "C", class_c_timeout=20,
                uplink_interval=3600, device_status_req_interval=24, flush_queue_on_activate=False))).id

    @_guard
    def ensure_device(self, tenant_id: str, definition: dict, dev_eui: str, join_eui: str, app_key: str,
                      name: str) -> None:
        tenant = self._tenant(tenant_id)
        device = api.Device(dev_eui=dev_eui, join_eui=join_eui, name=dev_eui, description=name,
                            application_id=self._application(tenant),
                            device_profile_id=self._profile(tenant, definition))
        if self._exists(self.devices.Get, api.GetDeviceRequest(dev_eui=dev_eui)):
            self._call(self.devices.Update, api.UpdateDeviceRequest(device=device))
        else:
            self._call(self.devices.Create, api.CreateDeviceRequest(device=device))
        # LoRaWAN 1.0.x has one root key. ChirpStack keeps it in the field named nwk_key.
        keys = api.DeviceKeys(dev_eui=dev_eui, nwk_key=app_key)
        if self._exists(self.devices.GetKeys, api.GetDeviceKeysRequest(dev_eui=dev_eui)):
            self._call(self.devices.UpdateKeys, api.UpdateDeviceKeysRequest(device_keys=keys))
        else:
            self._call(self.devices.CreateKeys, api.CreateDeviceKeysRequest(device_keys=keys))

    @_guard
    def ensure_gateway(self, tenant_id: str, gateway_id: str, name: str, stats_interval_s: int) -> None:
        gateway = api.Gateway(gateway_id=gateway_id, name=gateway_id, description=name,
                              tenant_id=self._tenant(tenant_id), stats_interval=stats_interval_s,
                              downlink_priority=10)  # 10 is what ChirpStack gives a new gateway
        if self._exists(self.gateways.Get, api.GetGatewayRequest(gateway_id=gateway_id)):
            self._call(self.gateways.Update, api.UpdateGatewayRequest(gateway=gateway))
        else:
            self._call(self.gateways.Create, api.CreateGatewayRequest(gateway=gateway))

    @_guard
    def remove(self, external_id: str, is_gateway: bool) -> None:
        if is_gateway:
            self._exists(self.gateways.Delete, api.DeleteGatewayRequest(gateway_id=external_id))
        else:
            self._exists(self.devices.Delete, api.DeleteDeviceRequest(dev_eui=external_id))

    @_guard
    def enqueue(self, dev_eui: str, command_id: str, f_port: int, payload: bytes, expires_at: datetime) -> None:
        item = api.DeviceQueueItem(id=command_id, dev_eui=dev_eui, confirmed=True, f_port=f_port, data=payload)
        item.expires_at.FromDatetime(expires_at)
        waiting = self._call(self.devices.GetQueue, api.GetDeviceQueueItemsRequest(dev_eui=dev_eui)).result
        if not any(i.id == command_id for i in waiting):
            self._call(self.devices.Enqueue, api.EnqueueDeviceQueueItemRequest(queue_item=item))


@lru_cache
def _connect(url: str, key_file: str, region: str, region_config: str) -> Network:
    return Network(url, Path(key_file).read_text().strip(), region, region_config)


def network() -> Network:
    s = settings()
    if s.demo_live:
        from app.demo import DemoNetwork
        return DemoNetwork()
    if not s.chirpstack_url:
        raise NetworkUnavailable("no LoRaWAN network server is configured")
    try:
        return _connect(s.chirpstack_url, s.chirpstack_key_file, s.lorawan_region, s.lorawan_region_config)
    except OSError as exc:
        raise NetworkUnavailable("the ChirpStack access key is missing") from exc
