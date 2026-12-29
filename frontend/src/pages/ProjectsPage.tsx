import { type SubmitEvent, useEffect, useState } from "react";

import {
  createProject,
  listProjects,
  messageOf,
  type Page,
  type ProjectSummary,
} from "../api/projects";
import { Pager } from "../components/Pager";

export function ProjectsPage() {
  const [offset, setOffset] = useState(0);
  const [projects, setProjects] = useState<Page<ProjectSummary>>();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    listProjects(offset, controller.signal)
      .then(setProjects)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [offset]);

  async function create(event: SubmitEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const project = await createProject(name, description);
      window.location.hash = `/projects/${project.id}`;
    } catch (reason) {
      setError(messageOf(reason));
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Projects</h1>
      <form className="row" onSubmit={(event) => void create(event)}>
        <label>
          Name{" "}
          <input
            required
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label>
          Description{" "}
          <input
            maxLength={5000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
        <button disabled={busy}>Create project</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {projects?.total === 0 && <p>No projects yet. Create one to upload source code.</p>}
      {projects && projects.total > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Description</th>
                <th className="number">Files</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {projects.items.map((project) => (
                <tr key={project.id}>
                  <td>
                    <a href={`#/projects/${project.id}`}>{project.name}</a>
                  </td>
                  <td>{project.description}</td>
                  <td className="number">{project.file_count.toLocaleString()}</td>
                  <td>{new Date(project.created_at).toLocaleDateString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {projects && <Pager offset={offset} total={projects.total} onChange={setOffset} />}
    </>
  );
}
