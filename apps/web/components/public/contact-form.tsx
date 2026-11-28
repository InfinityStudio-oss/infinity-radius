"use client";

import { useState, type FormEvent } from "react";
import { CheckCircle2, Loader2, Send } from "lucide-react";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { PUBLIC_CONTACT } from "@/lib/public-contact";

const LABEL_CLASS = "text-xs font-semibold uppercase tracking-wide text-slate-500";
const FIELD_CLASS =
  "mt-1.5 w-full border-b border-slate-300 bg-transparent pb-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:border-blue-600";

type Status = { kind: "idle" } | { kind: "sending" } | { kind: "sent" } | { kind: "error"; message: string };

function fieldValue(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiClientError) {
    if (error.status === 422) {
      return "Please check your details: a valid email and a message of at least 10 characters are required.";
    }
    // 429 (too many messages) and 503 (email delivery down) carry a
    // friendly, visitor-facing message from the API.
    if (error.status === 429 || error.status === 503) return error.message;
  }
  return `We couldn't send your message. Please try again or email ${PUBLIC_CONTACT.generalEmail}.`;
}

/**
 * Public contact form. Posts to the API's /public/contact endpoint, which
 * emails the enquiry to the team inbox with Reply-To set to the visitor.
 * Success is only shown after the API confirms the email was sent; any
 * failure shows the API's own message plus the direct email address.
 */
export function ContactForm() {
  const [status, setStatus] = useState<Status>({ kind: "idle" });

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setStatus({ kind: "sending" });

    try {
      await apiMutate("/api/v1/public/contact", {
        body: {
          name: fieldValue(form, "name"),
          business: fieldValue(form, "business"),
          email: fieldValue(form, "email"),
          phone: fieldValue(form, "phone"),
          business_type: fieldValue(form, "businessType"),
          message: fieldValue(form, "message"),
          website: fieldValue(form, "website"),
        },
      });
      formElement.reset();
      setStatus({ kind: "sent" });
    } catch (error) {
      setStatus({ kind: "error", message: errorMessage(error) });
    }
  }

  if (status.kind === "sent") {
    return (
      <div role="status" className="flex flex-col items-start gap-3 py-6">
        <CheckCircle2 size={32} className="text-emerald-600" aria-hidden="true" />
        <p className="text-lg font-semibold text-slate-900">Message sent. Thank you!</p>
        <p className="text-sm text-slate-600">
          We&apos;ve received your message and will reply to your email as soon as we can.
        </p>
        <button
          type="button"
          onClick={() => setStatus({ kind: "idle" })}
          className="mt-2 text-sm font-semibold text-blue-700 hover:underline"
        >
          Send another message
        </button>
      </div>
    );
  }

  const sending = status.kind === "sending";

  return (
    <form className="relative space-y-6" onSubmit={handleSubmit}>
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <div>
          <label htmlFor="contact-name" className={LABEL_CLASS}>
            Full Name
          </label>
          <input
            id="contact-name"
            name="name"
            type="text"
            autoComplete="name"
            placeholder="e.g. Amani Mushi"
            required
            minLength={2}
            maxLength={120}
            className={FIELD_CLASS}
          />
        </div>

        <div>
          <label htmlFor="contact-business" className={LABEL_CLASS}>
            Business / ISP Name
          </label>
          <input
            id="contact-business"
            name="business"
            type="text"
            autoComplete="organization"
            placeholder="e.g. Amani Networks Ltd"
            maxLength={160}
            className={FIELD_CLASS}
          />
        </div>

        <div>
          <label htmlFor="contact-email" className={LABEL_CLASS}>
            Email
          </label>
          <input
            id="contact-email"
            name="email"
            type="email"
            autoComplete="email"
            placeholder="you@business.co.tz"
            required
            maxLength={254}
            className={FIELD_CLASS}
          />
        </div>

        <div>
          <label htmlFor="contact-phone" className={LABEL_CLASS}>
            Phone (Optional)
          </label>
          <input
            id="contact-phone"
            name="phone"
            type="tel"
            autoComplete="tel"
            placeholder="+255 7XX XXX XXX"
            maxLength={32}
            className={FIELD_CLASS}
          />
        </div>

        <div className="sm:col-span-2">
          <label htmlFor="contact-type" className={LABEL_CLASS}>
            Business Type
          </label>
          <input
            id="contact-type"
            name="businessType"
            type="text"
            placeholder="e.g. ISP, WISP, Hotspot Operator"
            maxLength={80}
            className={FIELD_CLASS}
          />
        </div>

        <div className="sm:col-span-2">
          <label htmlFor="contact-message" className={LABEL_CLASS}>
            Message
          </label>
          <textarea
            id="contact-message"
            name="message"
            rows={4}
            placeholder="Tell us about your ISP or hotspot business"
            required
            minLength={10}
            maxLength={5000}
            className={FIELD_CLASS}
          />
        </div>
      </div>

      {/* Honeypot: hidden from people and assistive tech; bots fill it. */}
      <div aria-hidden="true" className="absolute -left-[10000px] h-px w-px overflow-hidden">
        <label htmlFor="contact-website">Website</label>
        <input id="contact-website" name="website" type="text" tabIndex={-1} autoComplete="off" />
      </div>

      <div>
        <button
          type="submit"
          disabled={sending}
          className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-wait disabled:opacity-70 sm:w-auto"
        >
          {sending ? (
            <>
              Sending… <Loader2 size={15} className="animate-spin" aria-hidden="true" />
            </>
          ) : (
            <>
              Send Message <Send size={15} aria-hidden="true" />
            </>
          )}
        </button>
        {status.kind === "error" ? (
          <p role="alert" className="mt-3 text-sm text-red-600">
            {status.message}
          </p>
        ) : (
          <p className="mt-2 text-xs text-slate-500">
            We&apos;ll reply to the email address you provide.
          </p>
        )}
      </div>
    </form>
  );
}
