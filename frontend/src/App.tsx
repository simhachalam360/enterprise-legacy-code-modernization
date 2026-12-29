import { Layout } from "./components/Layout";
import { HomePage } from "./pages/HomePage";
import { GraphPage } from "./pages/GraphPage";
import { ProjectPage } from "./pages/ProjectPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { SourcePage } from "./pages/SourcePage";
import { useRoute } from "./route";

export function App() {
  return <Layout>{page(useRoute())}</Layout>;
}

function page(route: string) {
  const project = /^\/projects\/(\d+)$/.exec(route);
  if (project) return <ProjectPage key={project[1]} projectId={Number(project[1])} />;
  const graph = /^\/projects\/(\d+)\/graph$/.exec(route);
  if (graph) return <GraphPage key={graph[1]} projectId={Number(graph[1])} />;
  const source = /^\/projects\/(\d+)\/files\/(\d+)\/(\d+)$/.exec(route);
  if (source) {
    const [projectId, fileId, line] = source.slice(1).map(Number);
    return <SourcePage key={route} projectId={projectId} fileId={fileId} line={line} />;
  }
  if (route === "/projects") return <ProjectsPage />;
  return <HomePage />;
}
