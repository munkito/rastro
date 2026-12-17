/** Bookmarks de DESIGN_SYSTEM.md §2.4: anillo exterior, separado del color de categoría. */
export const BOOKMARKS = ['red', 'orange', 'yellow', 'green', 'blue', 'purple'] as const
export type Bookmark = (typeof BOOKMARKS)[number]

export const BOOKMARK_COLORS: Record<Bookmark, string> = {
  red: '#e5484d',
  orange: '#f76b15',
  yellow: '#ffc53d',
  green: '#30a46c',
  blue: '#0090ff',
  purple: '#8e4ec6',
}

export const bookmarkColor = (b: string | null | undefined): string | undefined =>
  b && b in BOOKMARK_COLORS ? BOOKMARK_COLORS[b as Bookmark] : undefined

export const DIRECTIONS = ['forward', 'reverse', 'both', 'none'] as const
export const LINK_STYLES = ['solid', 'dashed', 'dotted'] as const
export const OVERLAY_KINDS = ['color', 'text', 'image'] as const
export const OVERLAY_POSITIONS = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw', 'center'] as const
