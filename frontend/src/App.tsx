import { Layout } from "./components/Layout";
import { HomePage } from "./pages/HomePage";
import { GraphPage } from "./pages/GraphPage";
import { ProgramPage } from "./pages/ProgramPage";
import { ProgramsPage } from "./pages/ProgramsPage";
import { ProjectPage } from "./pages/ProjectPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { QuestionsPage } from "./pages/QuestionsPage";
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
  const programs = /^\/projects\/(\d+)\/programs$/.exec(route);
  if (programs) return <ProgramsPage key={programs[1]} projectId={Number(programs[1])} />;
  const program = /^\/projects\/(\d+)\/programs\/(\d+)$/.exec(route);
  if (program) {
    const [projectId, programId] = program.slice(1).map(Number);
    return <ProgramPage key={route} projectId={projectId} programId={programId} />;
  }
  const questions = /^\/projects\/(\d+)\/questions$/.exec(route);
  if (questions) return <QuestionsPage key={questions[1]} projectId={Number(questions[1])} />;
  const source = /^\/projects\/(\d+)\/files\/(\d+)\/(\d+)$/.exec(route);
  if (source) {
    const [projectId, fileId, line] = source.slice(1).map(Number);
    return <SourcePage key={route} projectId={projectId} fileId={fileId} line={line} />;
  }
  if (route === "/projects") return <ProjectsPage />;
  return <HomePage />;
}
