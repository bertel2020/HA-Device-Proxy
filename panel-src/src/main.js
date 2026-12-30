import { DeviceProxyApp, DeviceProxyConfirm } from "./app.js";
import { Curve } from "./curve.js";
import { EnOceanGateways, EnOceanSenders, EnOceanTools } from "./enocean.js";
import { OneWireDevices } from "./onewire.js";
import { RecordPanel } from "./record.js";
import { PanelSearch } from "./palette.js";
import { ConnectionsPage } from "./pages/connections.js";
import { DetailPage } from "./pages/detail.js";
import { EditPage } from "./pages/edit.js";
import { EventsPage } from "./pages/events.js";
import { ImportDialog } from "./pages/import.js";
import { TraceAddDialog } from "./pages/trace-add.js";
import { TestCreateDialog } from "./pages/test-connection.js";
import { SettingsPage } from "./pages/settings.js";
import { TracePage } from "./pages/trace.js";
import { TraceFilePage } from "./pages/tracefile.js";

const elements = {
  "device-proxy": DeviceProxyApp,
  "dp-confirm": DeviceProxyConfirm,
  "dp-connections": ConnectionsPage,
  "dp-curve": Curve,
  "dp-detail": DetailPage,
  "dp-edit": EditPage,
  "dp-enocean-tools": EnOceanTools,
  "dp-eo-senders": EnOceanSenders,
  "dp-eo-gateways": EnOceanGateways,
  "dp-events": EventsPage,
  "dp-ow-devices": OneWireDevices,
  "dp-record": RecordPanel,
  "dp-import": ImportDialog,
  "dp-palette": PanelSearch,
  "dp-settings": SettingsPage,
  "dp-trace": TracePage,
  "dp-trace-add": TraceAddDialog,
  "dp-test-create": TestCreateDialog,
  "dp-tracefile": TraceFilePage,
};
for (const [name, element] of Object.entries(elements)) {
  if (!customElements.get(name)) customElements.define(name, element);
}
