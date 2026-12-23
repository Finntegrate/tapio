<!--
	Use this component for any error or refusal a person can see, so none of them can leave
	out the emergency line (#186).
-->
<script lang="ts">
	import EmergencyLine from './EmergencyLine.svelte';

	let { message }: { message: string } = $props();
</script>

<div role="alert" class="shrink-0 px-4 pb-2 text-sm">
	<p class="text-red-400">{message}</p>
	<EmergencyLine />
</div>
