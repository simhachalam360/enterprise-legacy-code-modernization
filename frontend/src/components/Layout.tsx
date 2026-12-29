import type { ReactNode } from "react";

export function Layout({ children }: { children: ReactNode }) {
  return (
    <>
      <header className="header">
        <span>Legacy Code Modernization Intelligence</span>
        <nav>
          <a href="#/">Status</a>
          <a href="#/projects">Projects</a>
        </nav>
      </header>
      <main className="main">{children}</main>
    </>
  );
}
