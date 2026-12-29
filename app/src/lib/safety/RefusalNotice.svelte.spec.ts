import { page } from 'vitest/browser';
import { describe, expect, it } from 'vitest';
import { render } from 'vitest-browser-svelte';
import RefusalNotice from './RefusalNotice.svelte';

describe('RefusalNotice.svelte', () => {
	it('shows the message together with the emergency line', async () => {
		render(RefusalNotice, { message: 'Something went wrong. Please try again.' });

		await expect
			.element(page.getByText('Something went wrong. Please try again.'))
			.toBeInTheDocument();
		await expect
			.element(page.getByRole('link', { name: 'In an emergency, call 112.' }))
			.toHaveAttribute('href', 'tel:112');
		await expect
			.element(
				page.getByRole('link', { name: 'MIELI Crisis Helpline, 24/7 in Finnish: 09 2525 0111' })
			)
			.toHaveAttribute('href', 'tel:+358925250111');
	});

	it('is announced to assistive technology', async () => {
		render(RefusalNotice, { message: 'Could not load the guide list.' });

		await expect.element(page.getByRole('alert')).toHaveTextContent('In an emergency, call 112.');
	});
});
