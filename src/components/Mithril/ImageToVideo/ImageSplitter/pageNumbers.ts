/**
 * The number for the next uploaded page: one past the highest in use, never the page count. After a page is deleted the
 * count is a number another page still has, and saving under it replaces that page's document and picture.
 */
export function nextPageIndex(pages: ReadonlyArray<{ pageIndex?: number }>): number {
  return pages.reduce((next, page) => Math.max(next, (page.pageIndex ?? -1) + 1), 0);
}
