/** The words a reply must have, as typed with commas in between. */
export const words = (text: string) =>
  text
    .split(",")
    .map((w) => w.trim())
    .filter(Boolean)
