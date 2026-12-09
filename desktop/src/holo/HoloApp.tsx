// The main surface: the brain fills the window; status, the live event stream, conversation, details and
// controls float above it and appear only when they have something to say. Four views share one scene.
import { AnimatePresence, motion } from "framer-motion";
import { Focus } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, useApp } from "../store/app";
import { ActivityStream } from "./ActivityStream";
import { CLASS_LABEL, classOf, type NodeClass } from "./graph/anatomy";
import { BrainCanvas } from "./graph/BrainCanvas";
import { ICON_OF } from "./graph/icons";
import { mergeDTO } from "./graph/model";
import { CATEGORY_LABEL, type Category } from "./graph/types";
import { LabelLayer, SpaceLabels } from "./LabelLayer";
import { MemoryExplorer } from "./MemoryExplorer";
import { NodeDetail } from "./NodeDetail";
import { ProcessPanel } from "./ProcessPanel";
import { RegionLegend } from "./RegionLegend";
import { useBrain } from "./store";
import { ViewSwitcher } from "./ViewSwitcher";

/** Loads /api/graph and refetches (debounced) when memory, tasks, coding jobs or sessions change. */
function useGraphSync() {
  const v = useApp((s) => s.versions);
  const key = `${v.memory}-${v.task}-${v.coding}-${v.session}-${v.connector}-${v.schedule}`;
  const setGraph = useBrain((s) => s.setGraph);
  const setLoad = useBrain((s) => s.setLoad);
  useEffect(() => {
    let alive = true;
    const t = setTimeout(
      () => {
        setLoad(true);
        api
          .graph(1500)
          .then((dto) => alive && setGraph(dto))
          .catch((e: Error) => alive && setLoad(false, e.message))
          .finally(() => alive && setLoad(false, useBrain.getState().loadError));
      },
      useBrain.getState().dto ? 900 : 0,
    );
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [key, setGraph, setLoad]);
}

function FilterRail() {
  const model = useBrain((s) => s.model);
  const hidden = useBrain((s) => s.hidden);
  const toggle = useBrain((s) => s.toggleCategory);
  const hiddenClasses = useBrain((s) => s.hiddenClasses);
  const toggleClass = useBrain((s) => s.toggleClass);
  const showOnly = useBrain((s) => s.showOnly);
  const focusNodes = useBrain((s) => s.focusNodes);
  const dto = useBrain((s) => s.dto);
  const setGraph = useBrain((s) => s.setGraph);
  const [open, setOpen] = useState(false);
  const counts = useMemo(() => {
    const c = new Map<Category, number>();
    for (const n of model?.nodes ?? []) c.set(n.category, (c.get(n.category) ?? 0) + 1);
    return [...c.entries()].sort((a, b) => b[1] - a[1]);
  }, [model]);
  const classes = useMemo(() => {
    const c = new Map<NodeClass, number>();
    for (const n of model?.nodes ?? []) c.set(classOf(n), (c.get(classOf(n)) ?? 0) + 1);
    return (Object.keys(CLASS_LABEL) as NodeClass[]).map((k) => [k, c.get(k) ?? 0] as const);
  }, [model]);
  const truncated = Object.entries(model?.truncated ?? {});

  async function loadMore(kind: string) {
    if (!dto) return;
    const have = dto.nodes.filter((n) => n.kind === kind).length;
    const extra = await api.graphCluster(kind, have);
    setGraph({ ...mergeDTO(dto, extra), truncated: { ...dto.truncated, [kind]: Math.max(0, (dto.truncated[kind] ?? 0) - extra.nodes.length) } });
  }

  return (
    <div className="pointer-events-auto flex flex-col items-start gap-1" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <AnimatePresence>
        {open && (
          <motion.ul initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 6 }} className="holo-panel mb-1 flex max-h-[60vh] flex-col overflow-y-auto py-1.5" aria-label="Wissensarten">
            {classes.map(([cls, n]) => {
              const off = hiddenClasses.has(cls);
              return (
                <li key={cls}>
                  <button type="button" onClick={() => toggleClass(cls)} aria-pressed={!off} className={`flex w-full items-center gap-2.5 px-3 py-1.5 text-left text-xs ${off ? "text-ink-faint line-through" : "text-ink hover:text-ink"}`}>
                    <span className="flex-1">{CLASS_LABEL[cls]}</span>
                    <span className="type-data text-ink-faint">{n}</span>
                  </button>
                </li>
              );
            })}
            <li className="mx-3 my-1 border-t border-seam" aria-hidden />
            {counts.map(([cat, n]) => {
              const Icon = ICON_OF[cat];
              const off = hidden.has(cat);
              return (
                <li key={cat} className="flex items-center">
                  <button type="button" onClick={() => toggle(cat)} aria-pressed={!off} className={`flex flex-1 items-center gap-2.5 px-3 py-1.5 text-left text-xs ${off ? "text-ink-faint" : "text-ink-dim hover:text-ink"}`}>
                    <Icon className="size-3.5" strokeWidth={1.5} />
                    <span className="flex-1">{CATEGORY_LABEL[cat]}</span>
                    <span className="type-data text-ink-faint">{n}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      showOnly(cat);
                      focusNodes((model?.nodes ?? []).filter((x) => x.category === cat).map((x) => x.id));
                    }}
                    aria-label={`Nur ${CATEGORY_LABEL[cat]} zeigen`}
                    title="Nur diese zeigen und hinfliegen"
                    className="px-2 text-ink-faint hover:text-arc"
                  >
                    <Focus className="size-3" />
                  </button>
                </li>
              );
            })}
            {hidden.size > 0 && (
              <li>
                <button type="button" onClick={() => showOnly(null)} className="w-full px-3 py-1.5 text-left text-xs text-arc">
                  Alle zeigen
                </button>
              </li>
            )}
            {truncated.map(([kind, n]) => (
              <li key={kind}>
                <button type="button" onClick={() => void loadMore(kind)} className="w-full px-3 py-1.5 text-left text-2xs text-ink-faint hover:text-ink">
                  + {n} weitere {kind} laden
                </button>
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
      <button type="button" className="type-data rounded px-1.5 py-1 text-[0.62rem] tracking-[0.12em] text-ink-faint uppercase hover:text-ink-dim">
        {model ? `${model.nodes.length} Knoten · ${model.edges.length} Verbindungen` : "Lade Gedächtnis …"}
      </button>
    </div>
  );
}

function Controls() {
  const overview = useBrain((s) => s.overview);
  return (
    <div className="pointer-events-auto flex items-center gap-1">
      <button
        type="button"
        className="flex h-9 items-center gap-2 rounded-full bg-plate px-3 text-[0.8125rem] text-ink-dim shadow-[0_0_0_1px_var(--color-seam)] hover:text-ink"
        onClick={() => overview()}
        title="Gesamtansicht (Doppelklick ins Leere)"
      >
        <Focus className="size-4" strokeWidth={1.8} />
        Gesamtansicht
      </button>
    </div>
  );
}

/** Left column below the status mark: what the current view needs – the live stream, processes or the explorer. */
function LeftColumn() {
  const view = useBrain((s) => s.view);
  const occluded = useBrain((s) => s.occludedBottom);
  const setOccludedLeft = useBrain((s) => s.setOccludedLeft);
  const ref = useRef<HTMLDivElement>(null);
  // the live view and the explorer have a tall panel: the scene is framed in the space right of it
  useEffect(() => {
    const el = ref.current;
    const wide = view === "activity" || view === "explorer";
    if (!el || !wide || typeof ResizeObserver === "undefined" || window.innerWidth < 900) {
      setOccludedLeft(0);
      return;
    }
    const ro = new ResizeObserver(() => setOccludedLeft(el.getBoundingClientRect().right));
    ro.observe(el);
    return () => {
      ro.disconnect();
      setOccludedLeft(0);
    };
  }, [view, setOccludedLeft]);
  // stays clear of the chat dock and the legend/filter at the bottom left
  const maxHeight = `calc(100vh - ${52 + 4.5 * 16 + occluded + (view === "brain" ? 210 : 70)}px)`;
  return (
    <div ref={ref} className="pointer-events-none absolute top-[4.5rem] left-5 flex w-[min(23rem,calc(100%-2.5rem))] flex-col gap-2" style={{ maxHeight }}>
      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={view === "explorer" ? "explorer" : view === "activity" ? "activity" : "stream"}
          initial={{ opacity: 0, x: -10 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -10 }}
          transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
          className="flex min-h-0 flex-col gap-2"
          style={{ maxHeight }}
        >
          {view === "explorer" ? (
            <MemoryExplorer />
          ) : view === "activity" ? (
            <>
              <div className="flex min-h-0 flex-[3] flex-col">
                <ProcessPanel />
              </div>
              <div className="hidden min-h-0 flex-[2] flex-col md:flex">
                <ActivityStream mode="full" />
              </div>
            </>
          ) : (
            <ActivityStream mode="compact" />
          )}
        </motion.div>
      </AnimatePresence>
    </div>
  );
}

/** The knowledge graph as one view of the app (formerly the start screen): memory, tasks, jobs and live
 *  activity as a 3D network, with the four arrangements, filters, the live stream and node details. */
export function GraphView() {
  useGraphSync();
  const view = useBrain((s) => s.view);
  const selected = useBrain((s) => s.selected);
  const loadError = useBrain((s) => s.loadError);
  const model = useBrain((s) => s.model);
  const setOccluded = useBrain((s) => s.setOccludedBottom);
  useEffect(() => setOccluded(0), [setOccluded]);

  return (
    <div className="relative h-full overflow-hidden bg-[#141414]">
      <div className="absolute inset-0">
        <BrainCanvas panelOpen={Boolean(selected)} />
      </div>
      <LabelLayer />
      <SpaceLabels />
      <div className="pointer-events-none absolute inset-0 flex flex-col">
        <header className="relative flex items-start gap-4 px-5 pt-5">
          <div className="pointer-events-auto">
            <ViewSwitcher />
          </div>
          <div className="ml-auto">
            <Controls />
          </div>
        </header>
        <div className="flex-1" />
        {loadError && !model && <p className="pointer-events-auto mx-auto mb-4 text-[0.8125rem] text-alarm">Gedächtnis nicht erreichbar: {loadError}</p>}
        <footer className="relative flex items-end px-5 pb-5">
          <div className="flex flex-col items-start gap-3">
            <AnimatePresence>
              {view === "brain" && (
                <motion.div key="legend" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="hidden md:block">
                  <RegionLegend />
                </motion.div>
              )}
            </AnimatePresence>
            <FilterRail />
          </div>
        </footer>
      </div>
      <LeftColumn />
      <NodeDetail />
    </div>
  );
}
