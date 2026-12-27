export function PageIntro({ eyebrow, title }: { eyebrow: string; title: string }) {
  return (
    <div className="mb-4 sm:mb-6">
      <div className="font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">{eyebrow}</div>
      <h2 className="font-display text-xl font-medium text-foreground">{title}</h2>
    </div>
  );
}
