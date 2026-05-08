export async function suggestNextSubdir(projectName, mode, rootPath) {
  const projectRoot = `${rootPath}/${projectName}`;
  try {
    const resp = await fetch(`/api/list-dirs?root=${encodeURIComponent(projectRoot)}`, { cache: 'no-store' });
    if (!resp.ok) throw new Error('list-dirs failed');
    const data = await resp.json();
    const dirs = (data && data.dirs) || [];
    let maxN = 0;
    const re = new RegExp(`^${mode}(\d{3})$`);
    for (const name of dirs) {
      const m = name.match(re);
      if (m) { const n = parseInt(m[1], 10) || 0; if (n > maxN) maxN = n; }
    }
    const next = String(maxN + 1).padStart(3, '0');
    return `${projectName}/${mode}${next}`;
  } catch {
    return `${projectName}/${mode}001`;
  }
}
