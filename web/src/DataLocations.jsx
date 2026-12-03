import React from 'react';

export default function DataLocations({locations}) {
  const entries = (locations || []).flatMap(entry => {
    try {
      const url = new URL(entry.url);
      return url.protocol === 'https:' && url.host === 'mast.stsci.edu' && !url.username && !url.password && !url.search
        ? [{...entry, link: url.href}] : [];
    } catch {
      return [];
    }
  });
  if (!entries.length) return null;
  return <details>
    <summary>Publisher data pointers</summary>
    <p>These links are listed by the paper. ARES has not downloaded the dataset or verified its reuse terms.</p>
    <ul>{entries.map(entry => <li key={JSON.stringify([entry.link, entry.programme, entry.observation])}>
      <a href={entry.link} target="_blank" rel="noreferrer">{entry.archive} archive</a>
      {entry.programme && ' · JWST programme ' + entry.programme}
      {entry.observation && ' · observation ' + entry.observation}
      <p>{entry.section}, paragraph {entry.paragraph}</p>
    </li>)}</ul>
  </details>;
}
