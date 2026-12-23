<!--
	The fixed emergency line (#186, see docs/specs/abuse-and-cost-controls.md#emergency-line).
	It is a translated string, never generated, so no failure upstream can take it away.
	Every message shown instead of an answer carries it: errors through RefusalNotice, and
	guardrail or no-source replies in MessageBubble.
-->
<script lang="ts">
	import * as m from '$lib/paraglide/messages.js';
</script>

<p class="text-sm text-pine-300">
	<a href="tel:112" class="underline hover:text-pine-100">{m.emergency_line()}</a>
</p>
