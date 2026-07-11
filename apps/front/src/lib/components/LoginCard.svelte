<script lang="ts">
  export let label: string = "Login";
  export let style: string = "";

  let email = "";
  let password = "";
  let submitted = false;

  function submit() {
    if (!email.trim()) return;
    submitted = true;
  }

  function reset() {
    submitted = false;
    password = "";
  }
</script>

<section class="login" {style}>
  <h3>{label}</h3>

  {#if submitted}
    <div class="success">
      <div class="check">✓</div>
      <p>Signed in as <strong>{email}</strong></p>
      <button class="ghost" on:click={reset}>Log out</button>
    </div>
  {:else}
    <form on:submit|preventDefault={submit}>
      <label>
        Email
        <input type="email" bind:value={email} placeholder="user@example.com" required />
      </label>
      <label>
        Password
        <input type="password" bind:value={password} placeholder="••••••••" required />
      </label>
      <button type="submit" class="primary" disabled={!email.trim() || !password}>Sign in</button>
    </form>
  {/if}

</section>

<style>
  .login {
    --accent: #2563eb;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    padding: 20px;
    background: #fff;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
    max-width: 340px;
  }
  h3 { margin: 0 0 16px; font-size: 18px; color: #111827; }
  form { display: grid; gap: 12px; }
  label { display: grid; gap: 6px; font-size: 13px; font-weight: 600; color: #374151; }
  input {
    padding: 10px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
    font-weight: 400;
  }
  input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37,99,235,0.15); }
  .primary {
    margin-top: 4px;
    padding: 11px;
    border: none;
    border-radius: 8px;
    background: var(--accent);
    color: #fff;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
  }
  .primary:disabled { opacity: 0.5; cursor: not-allowed; }
  .primary:not(:disabled):hover { background: #1d4ed8; }
  .success { display: grid; gap: 10px; justify-items: center; text-align: center; padding: 12px 0; }
  .check {
    width: 44px; height: 44px; border-radius: 50%;
    background: #ecfdf5; color: #10b981;
    display: grid; place-items: center; font-size: 22px;
  }
  .success p { margin: 0; font-size: 14px; color: #374151; }
  .ghost {
    padding: 8px 14px;
    border: 1px solid #e5e7eb;
    background: #fff;
    border-radius: 8px;
    color: #374151;
    cursor: pointer;
  }
  .ghost:hover { border-color: var(--accent); color: var(--accent); }
</style>
