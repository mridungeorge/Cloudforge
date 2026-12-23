// The phone layout's breakpoint, as Tailwind's md. Controls that only phones show are left out of the page
// elsewhere, so their text never doubles up with the desktop controls.
const PHONE = "(max-width: 767px)";
export function subscribePhone(onChange: () => void) {
  const query = matchMedia(PHONE);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
export function isPhone() {
  return matchMedia(PHONE).matches;
}

export type Pane = "diagram" | "chat" | "parts" | "details";
export const PANES: [Pane, string][] = [
  ["diagram", "Diagram"],
  ["chat", "Chat"],
  ["parts", "Parts"],
  ["details", "Details"],
];
