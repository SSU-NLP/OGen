<script lang="ts">
  export let label: string = "Tasks";
  /** Optional seed list of task labels. */
  export let items: string[] = ["Design the homepage", "Wire up the API", "Write tests"];
  export let style: string = "";

  type Task = { id: number; text: string; done: boolean };

  let seq = 0;
  let tasks: Task[] = items.map((text) => ({ id: seq++, text, done: false }));
  let draft = "";

  // Re-seed if the incoming list changes (e.g. via Controls panel).
  let lastItems = items;
  $: if (items !== lastItems) {
    lastItems = items;
    tasks = items.map((text) => ({ id: seq++, text, done: false }));
  }

  function add() {
    const text = draft.trim();
    if (!text) return;
    tasks = [...tasks, { id: seq++, text, done: false }];
    draft = "";
  }

  function toggle(id: number) {
    tasks = tasks.map((t) => (t.id === id ? { ...t, done: !t.done } : t));
  }

  function remove(id: number) {
    tasks = tasks.filter((t) => t.id !== id);
  }

  $: remaining = tasks.filter((t) => !t.done).length;
</script>

<section class="todo" {style}>
  <header class="todo-head">
    <h3>{label}</h3>
    <span class="count">{remaining} left</span>
  </header>

  <form class="todo-add" on:submit|preventDefault={add}>
    <input type="text" placeholder="Add a task…" bind:value={draft} />
    <button type="submit" class="add" disabled={!draft.trim()}>Add</button>
  </form>

  <ul class="todo-items">
    {#each tasks as task (task.id)}
      <li class:done={task.done}>
        <label>
          <input type="checkbox" checked={task.done} on:change={() => toggle(task.id)} />
          <span class="text">{task.text}</span>
        </label>
        <button class="del" on:click={() => remove(task.id)} aria-label="Delete task">✕</button>
      </li>
    {:else}
      <li class="empty">No tasks yet — add one above.</li>
    {/each}
  </ul>

</section>

<style>
  .todo {
    --accent: #2563eb;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    padding: 16px;
    background: #fff;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
    display: flex;
    flex-direction: column;
    gap: 12px;
    max-width: 420px;
  }
  .todo-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
  }
  h3 { margin: 0; font-size: 16px; color: #111827; }
  .count { font-size: 12px; color: #6b7280; }
  .todo-add { display: flex; gap: 8px; }
  .todo-add input {
    flex: 1;
    padding: 9px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
  }
  .todo-add input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37,99,235,0.15); }
  .add {
    padding: 9px 14px;
    border: none;
    border-radius: 8px;
    background: var(--accent);
    color: #fff;
    font-weight: 500;
    cursor: pointer;
  }
  .add:disabled { opacity: 0.5; cursor: not-allowed; }
  .add:not(:disabled):hover { background: #1d4ed8; }
  .todo-items { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .todo-items li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 8px 10px;
    border: 1px solid #f0f0f3;
    border-radius: 8px;
  }
  .todo-items li label { display: flex; align-items: center; gap: 10px; cursor: pointer; font-size: 14px; color: #374151; }
  .todo-items input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--accent); }
  li.done .text { text-decoration: line-through; color: #9ca3af; }
  li.empty { justify-content: center; color: #9ca3af; font-size: 13px; border: none; }
  .del {
    border: none;
    background: transparent;
    color: #cbd5e1;
    cursor: pointer;
    font-size: 13px;
    padding: 4px 6px;
    border-radius: 6px;
  }
  .del:hover { color: #ef4444; background: #fef2f2; }
</style>
