/** Shared by Dashboard and StockOverview -- both hero pages greet a
 * logged-in user the same way (issue #230). */
export function greetingFor(name: string): string {
  const hour = new Date().getHours();
  const timeOfDay = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening';
  return `Good ${timeOfDay}, ${name}.`;
}
