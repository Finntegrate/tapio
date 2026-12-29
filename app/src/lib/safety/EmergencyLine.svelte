<!--
	The fixed emergency line (#186, see docs/specs/abuse-and-cost-controls.md#emergency-line):
	112 and the general crisis line from crisis_resources.yaml. It is translated text plus
	numbers from emergency-contacts.json, never generated, so no failure upstream can take it
	away. backend/tests/guardrails/test_emergency_line_contacts.py fails if a number drifts from
	the YAML. Every message shown instead of an answer carries it: errors through
	RefusalNotice, and guardrail or no-source replies in MessageBubble.
-->
<script lang="ts">
	import * as m from '$lib/paraglide/messages.js';
	import contacts from './emergency-contacts.json';

	const [emergency, crisisLine] = contacts;
</script>

<ul class="text-sm text-pine-300">
	<li>
		<a href="tel:{emergency.tel}" class="underline hover:text-pine-100">
			{m.emergency_line({ phone: emergency.phone })}
		</a>
	</li>
	<li>
		<a href="tel:{crisisLine.tel}" class="underline hover:text-pine-100">
			{m.emergency_crisis_line({ phone: crisisLine.phone })}
		</a>
	</li>
</ul>
