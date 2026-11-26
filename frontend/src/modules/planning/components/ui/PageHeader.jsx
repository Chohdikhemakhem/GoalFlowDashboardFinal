export default function PageHeader({
  eyebrow,
  title,
  description,
  icon: Icon,
  meta,
  actions,
  className = "",
}) {
  return (
    <header className={`planning-page-header${className ? ` ${className}` : ""}`}>
      <div className="planning-page-header-main">
        {Icon && <span className="planning-page-header-icon" aria-hidden="true"><Icon size={20} /></span>}
        <div className="planning-page-header-copy">
          {eyebrow && <span className="planning-eyebrow">{eyebrow}</span>}
          <h2>{title}</h2>
          {description && <p>{description}</p>}
          {meta && <div className="planning-page-header-meta">{meta}</div>}
        </div>
      </div>
      {actions && <div className="planning-page-header-actions">{actions}</div>}
    </header>
  );
}

export function SectionHeader({ eyebrow, title, description, caption, actions, id }) {
  return (
    <div className="planning-section-heading planning-section-heading--shared">
      <div>
        {eyebrow && <span className="planning-eyebrow">{eyebrow}</span>}
        <h3 id={id}>{title}</h3>
        {description && <p>{description}</p>}
      </div>
      {(caption || actions) && (
        <div className="planning-section-heading-actions">
          {caption && <span className="planning-section-caption">{caption}</span>}
          {actions}
        </div>
      )}
    </div>
  );
}
