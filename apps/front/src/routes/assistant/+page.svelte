<script lang="ts">
  import { onMount } from "svelte";
  import { browser } from "$app/environment";
  import { marked } from "marked";
  import DOMPurify from "dompurify";
  import {
    OgentRuntime,
    UIRenderer,
    type ChatMessage,
    type ComponentMetadata,
    type ActionEffect,
  } from "@ogen/svelte";
  import {
    flowbiteDesignSystem as designSystem,
    flowbiteDesignSystemMetadata as defaultMetadata,
  } from "$lib/flowbite.ds";
  import "../../app.css";

  // Zero-UI demo: the assistant routes every request to the minimal response surface
  // (direct action / consent control / data / text), decided by policy-as-data on the
  // backend. Direct actions (e.g. theme) are applied here via the onEffect callback.

  const escapeHtml = (s: string): string =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const renderMarkdown = (text: string): string => {
    if (!browser) return escapeHtml(text);
    return DOMPurify.sanitize(marked.parse(text, { async: false }) as string);
  };

  let query = "";
  let runtime: OgentRuntime | null = null;
  let messages: ChatMessage[] = [];
  let chatContainer: HTMLElement | null = null;
  let dark = false;
  const activeMetadata: Record<string, ComponentMetadata> = defaultMetadata;

  const SUGGESTIONS = [
    "다크모드로 바꿔줘",
    "알림 켜고 싶어",
    "계정 삭제하고 싶어",
    "오늘 데이터 보여줘",
  ];

  // Apply a direct action the agent performed (no UI surface).
  const applyEffect = (effect: ActionEffect) => {
    if (effect?.key === "theme") {
      const v = effect.value;
      dark = v === "dark" ? true : v === "light" ? false : !dark;
    }
  };

  onMount(() => {
    runtime = new OgentRuntime("http://localhost:8011", {
      enableStreaming: true,
      onEffect: applyEffect,
    });
    const unsub = runtime.subscribe((state) => {
      messages = state.messages;
      setTimeout(() => {
        if (chatContainer) chatContainer.scrollTop = chatContainer.scrollHeight;
      }, 50);
    });
    return unsub;
  });

  const send = async (text: string) => {
    const message = text.trim();
    if (!message || !runtime) return;
    query = "";
    await runtime.sendChatMessage(message);
  };
  const handleSend = () => send(query);

  // Human-readable surface badge for the audit chip.
  const surfaceLabel = (s?: string) =>
    s === "direct_act" ? "⚡ 바로 실행 (UI 없음)"
    : s === "consent_ui" ? "🔐 동의 필요 → 화면 제공"
    : s === "data_ui" ? "📊 데이터 표시"
    : "💬 텍스트";
</script>

<div class="layout" class:dark>
  <header>
    <h1>Zero-UI Assistant</h1>
    <span class="tag">policy-as-data surface routing</span>
  </header>

  <main class="chat" bind:this={chatContainer}>
    <div class="message assistant">
      <div class="bubble">
        <div class="markdown">{@html renderMarkdown("안녕하세요! 무엇을 도와드릴까요? 최선의 UI는 종종 UI가 없는 것입니다.")}</div>
      </div>
    </div>

    {#each messages as message (message.id)}
      <div class="message {message.role}">
        <div class="bubble">
          {#if message.role === "user"}
            {message.content}
          {:else}
            {#each (message.segments ?? []) as seg, i (i)}
              {#if seg.type === "text"}
                {#if seg.text.trim()}
                  <div class="markdown">{@html renderMarkdown(seg.text)}</div>
                {/if}
              {:else if seg.type === "ui"}
                {#if seg.audit?.length}
                  <div class="audit">
                    <span class="surface">{surfaceLabel(seg.surface)}</span>
                    <span class="reason">{seg.audit[0]?.reason}</span>
                  </div>
                {/if}
                <div class="ui">
                  <UIRenderer node={seg.uiTree} components={designSystem} metadata={activeMetadata} />
                </div>
              {:else if seg.type === "action"}
                <div class="audit act">
                  <span class="surface">{surfaceLabel("direct_act")}</span>
                  <span class="reason">{seg.audit?.[0]?.reason}</span>
                </div>
              {/if}
            {/each}
            {#if message.isStreaming && (message.segments ?? []).length === 0}
              <div class="responding">Responding…</div>
            {/if}
          {/if}
        </div>
      </div>
    {/each}
  </main>

  <div class="suggestions">
    {#each SUGGESTIONS as s}
      <button class="chip" on:click={() => send(s)}>{s}</button>
    {/each}
  </div>

  <form class="input-box" on:submit|preventDefault={handleSend}>
    <input bind:value={query} placeholder="메시지를 입력하세요…" />
    <button type="submit" disabled={!query.trim()}>Send</button>
  </form>
</div>

<style>
  .layout {
    display: flex;
    flex-direction: column;
    height: 100vh;
    max-width: 820px;
    margin: 0 auto;
    background: #ffffff;
    color: #111827;
    transition: background 0.2s, color 0.2s;
  }
  .layout.dark { background: #0f172a; color: #e5e7eb; }
  header {
    display: flex;
    align-items: baseline;
    gap: 0.6rem;
    padding: 1rem 1.25rem;
    border-bottom: 1px solid rgba(127, 127, 127, 0.2);
  }
  header h1 { font-size: 1.1rem; margin: 0; }
  .tag { font-size: 0.75rem; opacity: 0.6; }
  .chat { flex: 1; overflow-y: auto; padding: 1rem 1.25rem; display: flex; flex-direction: column; gap: 0.85rem; }
  .message { display: flex; }
  .message.user { justify-content: flex-end; }
  .bubble {
    max-width: 80%;
    padding: 0.65rem 0.9rem;
    border-radius: 14px;
    background: rgba(127, 127, 127, 0.1);
    line-height: 1.5;
  }
  .message.user .bubble { background: #2563eb; color: #fff; }
  .audit {
    display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
    font-size: 0.72rem; margin-bottom: 0.5rem;
    padding: 0.35rem 0.55rem; border-radius: 8px;
    background: rgba(37, 99, 235, 0.1); border: 1px dashed rgba(37, 99, 235, 0.4);
  }
  .audit.act { background: rgba(16, 185, 129, 0.12); border-color: rgba(16, 185, 129, 0.5); margin-bottom: 0; }
  .audit .surface { font-weight: 600; }
  .audit .reason { opacity: 0.75; }
  .ui { margin-top: 0.25rem; }
  .responding { opacity: 0.6; font-style: italic; }
  .suggestions { display: flex; flex-wrap: wrap; gap: 0.4rem; padding: 0 1.25rem 0.5rem; }
  .chip {
    font-size: 0.78rem; padding: 0.3rem 0.7rem; border-radius: 999px; cursor: pointer;
    border: 1px solid rgba(127, 127, 127, 0.35); background: transparent; color: inherit;
  }
  .chip:hover { background: rgba(127, 127, 127, 0.12); }
  .input-box { display: flex; gap: 0.5rem; padding: 0.75rem 1.25rem 1rem; border-top: 1px solid rgba(127, 127, 127, 0.2); }
  .input-box input {
    flex: 1; padding: 0.6rem 0.8rem; border-radius: 10px; font-size: 0.95rem;
    border: 1px solid rgba(127, 127, 127, 0.35); background: transparent; color: inherit;
  }
  .input-box button {
    padding: 0.6rem 1.1rem; border-radius: 10px; border: none; cursor: pointer;
    background: #2563eb; color: #fff; font-weight: 600;
  }
  .input-box button:disabled { opacity: 0.5; cursor: default; }
  .markdown :global(p) { margin: 0.3rem 0; }
</style>
