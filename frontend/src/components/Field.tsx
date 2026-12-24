import { useCallback, useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

/**
 * Blur-first validation:
 * - typing in a fresh field never shows an error;
 * - leaving the field (blur) checks it;
 * - focusing or typing into a field with an error clears the error straight away;
 * - submit checks every field and moves focus to the first problem (the button is never disabled).
 */
export function useField(validate: (value: string) => string | null, initial = "") {
  const id = useId();
  const [value, setValue] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  const check = useCallback((): boolean => {
    const message = validate(value);
    setError(message);
    return message === null;
  }, [validate, value]);

  const focus = useCallback(() => {
    const el = document.getElementById(id);
    el?.focus();
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [id]);

  return {
    id,
    value,
    setValue,
    error,
    /** Show an error that came from the server (e.g. "no account with this email"). */
    setError,
    check,
    focus,
    inputProps: {
      value,
      onChange: (e: { target: { value: string } }) => {
        setValue(e.target.value);
        if (error) setError(null);
      },
      onBlur: () => setError(validate(value)),
      onFocus: () => {
        if (error) setError(null);
      },
    },
  };
}

export type Field = ReturnType<typeof useField>;

/** Check all fields; focus the first one with a problem. Returns true when everything is valid. */
export function checkAll(fields: Field[]): boolean {
  let firstBad: Field | null = null;
  for (const f of fields) {
    if (!f.check() && !firstBad) firstBad = f;
  }
  firstBad?.focus();
  return firstBad === null;
}

interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "value" | "onChange" | "onBlur" | "onFocus" | "prefix"> {
  label: string;
  field: Field;
  hint?: ReactNode;
  /** Shown inside the box before the text, e.g. "₹". */
  prefix?: string;
  multiline?: boolean;
}

export function TextField({ label, field, hint, prefix, multiline, className = "", ...rest }: TextFieldProps) {
  const messageId = `${field.id}-msg`;
  const invalid = field.error !== null;
  const described = hint || invalid ? messageId : undefined;
  const boxClass =
    "flex min-h-11 w-full items-center rounded-md border bg-raised text-ink transition-colors " +
    "focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus " +
    (invalid ? "border-debit" : "border-field");
  const inputClass = "w-full min-w-0 bg-transparent px-3 py-2 text-base outline-none placeholder:text-muted";

  return (
    <div className={className}>
      <label htmlFor={field.id} className="mb-1 block text-sm font-medium">
        {label}
      </label>
      <div className={boxClass}>
        {prefix && (
          <span className="pl-3 text-muted" aria-hidden="true">
            {prefix}
          </span>
        )}
        {multiline ? (
          <textarea
            id={field.id}
            rows={2}
            className={`${inputClass} resize-none`}
            aria-invalid={invalid || undefined}
            aria-describedby={described}
            maxLength={rest.maxLength}
            {...field.inputProps}
          />
        ) : (
          <input id={field.id} className={inputClass} aria-invalid={invalid || undefined} aria-describedby={described} {...rest} {...field.inputProps} />
        )}
      </div>
      {/* The error replaces the hint in the same slot, so the layout doesn't jump. */}
      {(invalid || hint) && (
        <p id={messageId} className={`mt-1 text-sm ${invalid ? "text-debit" : "text-muted"}`} role={invalid ? "alert" : undefined}>
          {invalid ? field.error : hint}
        </p>
      )}
    </div>
  );
}
