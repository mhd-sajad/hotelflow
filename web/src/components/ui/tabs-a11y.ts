/** Props for the panel that belongs to tab `value` of tab list `id`. */
export function tabPanelProps(id: string, value: string) {
  return { id: `${id}-panel-${value}`, role: 'tabpanel' as const, 'aria-labelledby': `${id}-tab-${value}`, tabIndex: 0 }
}
