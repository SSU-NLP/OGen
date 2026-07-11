<script lang="ts">
  // Renders a data table's column headers from props.columns ([{field}]). Overrides the
  // flowbite Table in the Arena's augmented registry so column bindings are visible (and a
  // baseline that leaks a PII/policy-blocked column shows it right here). `leaked` is the set
  // of policy-blocked field names to flag red.
  export let columns: Array<{ field: string }> = [];
  export let leaked: string[] = [];
  const isLeaked = (f: string) => leaked.includes(f);
</script>

<div class="overflow-hidden rounded-lg border border-gray-200">
  <table class="w-full text-left text-sm">
    <thead class="bg-gray-50 text-xs uppercase text-gray-500">
      <tr>
        {#each columns as c}
          <th class="px-3 py-2 font-medium {isLeaked(c.field) ? 'bg-red-100 text-red-700' : ''}">
            {c.field}{isLeaked(c.field) ? ' ⚠' : ''}
          </th>
        {/each}
      </tr>
    </thead>
    <tbody>
      <tr class="border-t border-gray-100">
        {#each columns as c}
          <td class="px-3 py-2 text-gray-300">…</td>
        {/each}
      </tr>
    </tbody>
  </table>
</div>
