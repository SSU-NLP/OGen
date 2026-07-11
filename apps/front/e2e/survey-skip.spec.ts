import { test, expect } from '@playwright/test';

// Reproduces the reported bug: "when generation takes long, the trial just gets skipped."
// We mock the two /arena generation endpoints. Every generation is slow (1.2s) to
// emulate a long generation. The 3rd distinct trial's Ogen spec comes back NULL on
// every attempt — emulating a hard/long task the model fails to produce a spec for.
// A correct survey must still present all 10 trials and record 10 votes.

const validSpec = (label: string) => ({ type: 'Button', props: { label } });

// Covers BOTH silent-skip paths: (1) empty/long generation, (2) a spec that throws at
// render time. A real participant reads each task (>350ms) and must never have a trial
// auto-advance past them — every shown task gets a real vote.
test('no trial is silently skipped (empty-gen or render-crash)', async ({ page }) => {
  const votedTrialIds: string[] = [];
  const seenQueries = new Map<string, number>();
  let ordinal = 0;
  let badCalls = 0; // gen attempts spent on the "hard" 3rd trial

  page.on('console', (m) => console.log('  [page]', m.text()));

  // generation: slow always. The 3rd distinct trial's Ogen spec comes back NULL for the
  // first loadTrial's 3 attempts (long gen that fails), then succeeds on a manual retry —
  // emulating transient slowness. A correct survey must keep the participant on the trial
  // (Retry) and never silently skip it.
  // a spec that CRASHES the renderer: Carousel reads images.length, and the metadata
  // default only fills `undefined` (not null), so null reaches the component and throws.
  const crashSpec = { type: 'Carousel', props: { images: null } };
  await page.route('**/arena/ui', async (route) => {
    const q = (route.request().postDataJSON()?.query ?? '') as string;
    if (!seenQueries.has(q)) seenQueries.set(q, ++ordinal);
    const ord = seenQueries.get(q)!;
    await new Promise((r) => setTimeout(r, 700)); // long generation
    let spec: any = validSpec(`ogen:${q}`);
    if (ord === 3) { badCalls += 1; if (badCalls <= 3) spec = null; } // empty-gen → Retry
    if (ord === 5) spec = crashSpec; // renders but throws → trialBroken auto-skip path
    await route.fulfill({ json: { spec } });
  });
  await page.route('**/arena/baseline-ui', async (route) => {
    const q = (route.request().postDataJSON()?.query ?? '') as string;
    await new Promise((r) => setTimeout(r, 700));
    await route.fulfill({ json: { spec: validSpec(`base:${q}`) } });
  });
  // compliance trials (if any sampled) — keep them valid & instant
  await page.route('**/arena/binding', (route) => route.fulfill({ json: { spec: validSpec('bind') } }));
  await page.route('**/arena/baseline-binding', (route) => route.fulfill({ json: { spec: validSpec('bbind') } }));

  const voteBodies: any[] = [];
  await page.route('**/survey/vote', async (route) => {
    const body = route.request().postDataJSON();
    voteBodies.push(body);
    votedTrialIds.push(body.trial_id);
    await route.fulfill({ json: { ok: true, id: 'mock' } });
  });

  await page.goto('/arena/survey');
  await page.getByLabel('Participant name or number').fill('P01');
  await page.getByRole('button', { name: 'Start' }).click();

  const taskNumbersSeen: number[] = [];
  let retries = 0;
  const done = page.getByText('Thank you!');
  for (let i = 0; i < 20; i++) {
    const voteBtn = page.getByRole('button', { name: '👈 Design A' });
    const retryBtn = page.getByRole('button', { name: 'Retry' });
    // wait until the trial is interactive, needs a retry, or we reached the done screen
    await Promise.race([
      done.waitFor({ state: 'visible', timeout: 60_000 }).catch(() => {}),
      voteBtn.waitFor({ state: 'visible', timeout: 60_000 }).catch(() => {}),
      retryBtn.waitFor({ state: 'visible', timeout: 60_000 }).catch(() => {}),
    ]);
    if (await done.isVisible()) break;

    if (await retryBtn.isVisible()) {
      retries += 1;
      await retryBtn.click();
      await retryBtn.waitFor({ state: 'detached', timeout: 60_000 }).catch(() => {});
      continue; // not a vote — stay on this trial
    }

    // Simulate a human reading the task before voting (longer than the 350ms broken-skip
    // timer). A real participant always crosses this window; a too-fast bot would not.
    await page.waitForTimeout(600);
    if (await done.isVisible()) break;
    if (await retryBtn.isVisible()) continue;

    await expect(voteBtn).toBeEnabled({ timeout: 60_000 });
    const counter = await page.getByText(/Task \d+ of \d+/).textContent();
    const n = Number(/Task (\d+)/.exec(counter ?? '')?.[1]);
    taskNumbersSeen.push(n);
    await voteBtn.click();
    // ensure we leave this trial before grabbing the next one's button
    await voteBtn.waitFor({ state: 'detached', timeout: 60_000 }).catch(() => {});
  }

  console.log('  retry clicks:', retries);

  console.log('  task numbers the participant actually saw+voted:', taskNumbersSeen.join(','));
  console.log('  votes recorded:', votedTrialIds.length);

  // The participant should have been shown and voted on all 10 trials, in order 1..10.
  expect(taskNumbersSeen).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  expect(votedTrialIds.length).toBe(10);
  // every vote carries the entered participant label and one stable session id
  expect(voteBodies.every((b) => b.participant === 'P01')).toBe(true);
  expect(new Set(voteBodies.map((b) => b.session_id)).size).toBe(1);
});

test('same browser, different participants get distinct session ids', async ({ page }) => {
  const voteBodies: any[] = [];
  await page.route('**/arena/ui', (route) => route.fulfill({ json: { spec: { type: 'Button', props: { label: 'x' } } } }));
  await page.route('**/arena/baseline-ui', (route) => route.fulfill({ json: { spec: { type: 'Button', props: { label: 'y' } } } }));
  await page.route('**/survey/vote', async (route) => {
    voteBodies.push(route.request().postDataJSON());
    await route.fulfill({ json: { ok: true, id: 'mock' } });
  });

  // one participant casts one vote, then the next person uses the SAME browser
  async function runOnce(name: string) {
    await page.goto('/arena/survey');
    await page.getByLabel('Participant name or number').fill(name);
    await page.getByRole('button', { name: 'Start' }).click();
    const voteBtn = page.getByRole('button', { name: '👈 Design A' });
    await expect(voteBtn).toBeEnabled({ timeout: 30_000 });
    await voteBtn.click();
    await voteBtn.waitFor({ state: 'detached', timeout: 30_000 }).catch(() => {});
  }

  await runOnce('P01');
  await runOnce('P02');

  const p01 = voteBodies.find((b) => b.participant === 'P01');
  const p02 = voteBodies.find((b) => b.participant === 'P02');
  expect(p01 && p02).toBeTruthy();
  // Start is gated on a participant id, and each run mints a fresh session — no collision.
  expect(p01.session_id).not.toBe(p02.session_id);
});
