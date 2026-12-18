import { describe, expect, it } from 'vitest';

import { postingDisplayName } from './postingCopy';

/**
 * posting-company-name T20 RED: the display chain of AC-12 with the title fallback kept (ADR-0045,
 * owner decision 8): company, then job title, then the fetched page title, then the preview.
 *
 * The posting is built as a variable, so `title` rides along before the helper's type names it.
 */
describe('postingDisplayName', () => {
  const preview = 'We are looking for a platform engineer…';
  const base = { company: null, job_title: null, title: null, preview };

  it('prefers the company', () => {
    const posting = { ...base, company: 'Acme Corp', job_title: 'Data Engineer', title: 'Page' };

    expect(postingDisplayName(posting)).toBe('Acme Corp');
  });

  it('falls back to the job title when there is no company', () => {
    const posting = { ...base, job_title: 'Data Engineer', title: 'Page' };

    expect(postingDisplayName(posting)).toBe('Data Engineer');
  });

  it('falls back to the fetched title when company and job title are null', () => {
    const posting = { ...base, title: 'Fetched Page Title' };

    expect(postingDisplayName(posting)).toBe('Fetched Page Title');
  });

  it('falls back to the preview when there is nothing else', () => {
    expect(postingDisplayName(base)).toBe(preview);
  });

  it('treats company and job_title left undefined by an old API as absent, keeping the title', () => {
    const old = { title: 'Fetched Page Title', preview } as unknown as Parameters<
      typeof postingDisplayName
    >[0];

    expect(postingDisplayName(old)).toBe('Fetched Page Title');
  });
});
