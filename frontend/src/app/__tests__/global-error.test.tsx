import { describe, it, expect, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { fireEvent, render, screen } from '@testing-library/react';
import GlobalError from '../global-error';

const stylesheet = vi.hoisted(() => ({ loaded: false }));
vi.mock('../globals.css', () => {
  stylesheet.loaded = true;
  return {};
});

describe('the page shown when the app itself fails', () => {
  it('brings its own dark html element and the stylesheet', () => {
    const markup = renderToStaticMarkup(<GlobalError reset={() => {}} />);
    const page = new DOMParser().parseFromString(markup, 'text/html');

    expect(page.documentElement.getAttribute('class')).toBe('dark');
    expect([...page.body.classList]).toEqual(
      expect.arrayContaining(['bg-base', 'text-primary'])
    );
    expect(page.body.textContent).toContain('Something went wrong and this page could not be shown.');
    // The root layout is not rendered with this page, so it loads the styles itself.
    expect(stylesheet.loaded).toBe(true);
  });

  it('offers to try again', () => {
    const reset = vi.fn();
    render(<GlobalError reset={reset} />, { container: document as unknown as HTMLElement });

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(reset).toHaveBeenCalledTimes(1);
  });
});
