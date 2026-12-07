"use client";

import { MailCheck } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { Button, Card } from "@/components/ui/primitives";
import { authClient } from "@/lib/auth-client";

function VerifyEmailInner() {
  const params = useSearchParams();
  const email = params.get("email") || "";
  const [sending, setSending] = useState(false);

  async function handleResend() {
    if (!email) {
      toast.error("Return to login to request a new verification link.");
      return;
    }
    setSending(true);
    try {
      await authClient.sendVerificationEmail({ email, callbackURL: "/chat" });
      toast.success("Verification email resent. Check your inbox or dev console.");
    } catch {
      toast.error("Could not resend verification email.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg)] p-4">
      <Card className="w-full max-w-md p-8 text-center">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--accent-soft)] text-[var(--accent)]">
          <MailCheck className="h-6 w-6" />
        </div>
        <h1 className="text-xl font-semibold">Verify your email address</h1>
        <p className="mt-2 text-sm text-[var(--text-muted)]">
          We sent a verification link to{" "}
          <span className="font-medium text-[var(--text)]">{email || "your email"}</span>. You must
          verify your email before accessing InsightForge.
        </p>
        <div className="mt-6 space-y-3">
          <Button variant="outline" className="w-full" onClick={handleResend} disabled={sending}>
            {sending ? "Sending..." : "Resend verification email"}
          </Button>
          <Link
            href="/login"
            className="block text-xs font-medium text-[var(--accent)] hover:underline"
          >
            Back to sign in
          </Link>
        </div>
      </Card>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense>
      <VerifyEmailInner />
    </Suspense>
  );
}
