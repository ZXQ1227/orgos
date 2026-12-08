"use client";

export type SwitcherOrg = {
  id: string;
  name: string;
};

export function OrganizationSwitcher({
  organizations,
  value,
  onChange,
  ariaLabel = "切换组织",
}: {
  organizations: SwitcherOrg[];
  value: string;
  onChange: (nextOrgId: string) => void;
  ariaLabel?: string;
}) {
  const selected = organizations.find((org) => org.id === value);
  const initial = (selected?.name || "O").slice(0, 1).toUpperCase();

  return (
    <label className="company-switcher">
      <span className="company-avatar" aria-hidden="true">{initial}</span>
      <span className="company-name">{selected?.name || "选择组织"}</span>
      <select
        aria-label={ariaLabel}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        {organizations.map((org) => (
          <option key={org.id} value={org.id}>
            {org.name}
          </option>
        ))}
      </select>
    </label>
  );
}
