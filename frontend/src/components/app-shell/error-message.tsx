import Link from "next/link";

/** The API's message when a guest uses an editor-only feature (`require_editor`). */
export const EDITOR_REQUIRED = "Sign in as an editor to use this feature.";

/** An error line that links guests to editor sign-in when the API asks for it. */
export function ErrorMessage({ message, className }: { message: string; className?: string }) {
  return (
    <p role="alert" className={className}>
      {message}
      {message === EDITOR_REQUIRED && (
        <>
          {" "}
          <Link href="/editor" className="font-medium underline">Editor sign in</Link>
        </>
      )}
    </p>
  );
}
