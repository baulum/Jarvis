// Lead export of the Kundensuche: asks the Core for the file, lets Sir choose where it goes (Downloads first), and
// reports with one toast – with "Im Finder zeigen" where the app can do that.
import { useCallback, useRef, useState } from "react";
import { canReveal, revealPath, saveBytes } from "../lib/native";
import { EXPORT_FORMATS, fallbackExportName, type ExportFormat, type SalesExportRequest } from "../lib/sales";
import { api, useApp } from "../store/app";

export interface ExportJob extends SalesExportRequest {
  /** which button is busy ("all", "selection", or the lead id) */
  key: string;
  /** company name of a single lead, for the file name when the Core's header is unreadable */
  leadName?: string | null;
}

function baseName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function useLeadExport() {
  const [busy, setBusy] = useState<{ key: string; format: ExportFormat } | null>(null);
  const [doneKey, setDoneKey] = useState<string | null>(null);
  const running = useRef(false);
  const pushToast = useApp((s) => s.pushToast);

  const run = useCallback(
    async (job: ExportJob): Promise<string | null> => {
      if (running.current) return null; // one export at a time: a double click must not write two files
      running.current = true;
      setBusy({ key: job.key, format: job.format });
      setDoneKey(null);
      try {
        const { leadName } = job;
        const request: SalesExportRequest = { format: job.format };
        if (job.campaign_id) request.campaign_id = job.campaign_id;
        if (job.status) request.status = job.status;
        if (job.lead_ids?.length) request.lead_ids = job.lead_ids;
        const file = await api.sales.exportLeads(request);
        const single = (request.lead_ids?.length ?? 0) === 1;
        const name = file.filename ?? fallbackExportName(request.format, { leadName, single });
        const fmt = EXPORT_FORMATS.find((f) => f.id === request.format)!;
        const path = await saveBytes(name, new Uint8Array(await file.blob.arrayBuffer()), { name: fmt.name, extensions: [fmt.id], mime: fmt.mime }, { startInDownloads: true });
        if (!path) return null; // the save dialog was cancelled: nothing to report
        const count = file.count;
        pushToast({
          tone: "ok",
          title: "Export gespeichert",
          body: [count === null ? null : count === 1 ? "1 Lead" : `${count} Leads`, baseName(path)].filter(Boolean).join(" · "),
          ...(canReveal() ? { run: { label: "Im Finder zeigen", onClick: () => void revealPath(path) } } : {}),
        });
        setDoneKey(job.key);
        setTimeout(() => setDoneKey((k) => (k === job.key ? null : k)), 2200);
        return path;
      } catch (e) {
        pushToast({ tone: "bad", title: "Export fehlgeschlagen", body: errorText(e) });
        return null;
      } finally {
        running.current = false;
        setBusy(null);
      }
    },
    [pushToast],
  );

  return { run, busy, doneKey };
}
