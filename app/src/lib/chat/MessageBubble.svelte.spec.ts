import { page } from 'vitest/browser';
import { describe, expect, it } from 'vitest';
import { render } from 'vitest-browser-svelte';
import MessageBubble from './MessageBubble.svelte';

const emergencyLink = () => page.getByRole('link', { name: 'In an emergency, call 112.' });

describe('MessageBubble.svelte', () => {
	it('carries the emergency line on a reply shown instead of an answer', async () => {
		render(MessageBubble, {
			message: {
				id: '1',
				role: 'assistant',
				content: 'Tapio cannot help with this.',
				replacesAnswer: true
			}
		});

		await expect.element(emergencyLink()).toHaveAttribute('href', 'tel:112');
	});

	it('leaves the emergency line off an ordinary answer', async () => {
		render(MessageBubble, {
			message: { id: '1', role: 'assistant', content: 'Apply through Enter Finland.' }
		});

		await expect.element(page.getByText('Apply through Enter Finland.')).toBeInTheDocument();
		await expect.element(emergencyLink()).not.toBeInTheDocument();
	});

	it('waits for a refusal to finish streaming before adding the line', async () => {
		render(MessageBubble, {
			message: { id: '1', role: 'assistant', content: '', replacesAnswer: true, isStreaming: true }
		});

		await expect.element(emergencyLink()).not.toBeInTheDocument();
	});
});
