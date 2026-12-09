// The 3D knowledge graph pulls in three.js: it is loaded only when Sir opens it.
import { lazy } from "react";

export const LazyGraphView = lazy(() => import("../views/GraphView").then((m) => ({ default: m.GraphView })));
