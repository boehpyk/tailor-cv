import { describe, expect, it } from 'vitest';

import { postingDisplayName } from './postingCopy';

/** posting-company-name T20 RED: the display chain of AC-12, company → job title → preview. */
describe('postingDisplayName', () => {
  const preview = 'We are looking for a platform engineer…';

  it('prefers the company', () => {
    expect(postingDisplayName({ company: 'Acme Corp', job_title: 'Data Engineer', preview })).toBe(
      'Acme Corp',
    );
  });

  it('falls back to the job title when there is no company', () => {
    expect(postingDisplayName({ company: null, job_title: 'Data Engineer', preview })).toBe(
      'Data Engineer',
    );
  });

  it('falls back to the preview when there is neither', () => {
    expect(postingDisplayName({ company: null, job_title: null, preview })).toBe(preview);
  });

  it('treats fields an old API left undefined as absent', () => {
    const old = { preview } as unknown as Parameters<typeof postingDisplayName>[0];

    expect(postingDisplayName(old)).toBe(preview);
  });
});
