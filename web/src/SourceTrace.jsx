import React from 'react';

const labels = {
  open_archive: 'Original open archive verified',
  project_original: 'Uploaded original verified; independence not established',
  project_excerpt: 'Project-supplied excerpt; original file not verified',
  catalogue_record: 'Catalogue entry only; not original evidence',
  abstract_only: 'Abstract only; not original results',
  original_unverified: 'Original not verified; discovery context only',
};

export default function SourceTrace({trace}) {
  const label = labels[trace?.status];
  return label ? <p><strong>Source check:</strong> {label}</p> : null;
}
