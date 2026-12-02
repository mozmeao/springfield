# Component CSS

Pure CSS only (no preprocessors). Import into [`flare.css`](/springfield/media/css/cms/flare.css) using the `components` layer.

**Location**: `/media/css/cms/flare-{component-name}.css`

**Conventions**:

- Prefix classes with `fl-{component-name}-`
- Use the Figma design tokens (names with `__`, see [Naming Conventions](../css/css_conventions.html#tokens-vs-variables)) instead of literal colors, sizes and shadows

**Example** (`flare-banner.css`):

```css
.fl-banner {
  display: flex;
  flex-direction: column;
  gap: var(--spacing__lg);
  background: var(--theme__background);
}

@media (min-width: 768px) {
  .fl-banner {
    flex-direction: row;
  }
}

.fl-banner-body,
.fl-banner-reverse .fl-banner-media {
  order: 2;
}

.fl-banner-media,
.fl-banner-reverse .fl-banner-body {
  order: 1;
}
```

Import in `flare.css`:

```css
@import 'flare-banner.css' layer(components);
```

See [CSS Architecture](../css/css_build.html) for more details.
