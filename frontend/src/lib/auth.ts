import { betterAuth } from "better-auth";
import { jwt } from "better-auth/plugins";
import Database from "better-sqlite3";
import nodemailer from "nodemailer";
import { Pool } from "pg";

function createAuthDatabase() {
  const url = (process.env.AUTH_DATABASE_URL || "").trim();
  if (url.startsWith("postgres://") || url.startsWith("postgresql://")) {
    return new Pool({ connectionString: url });
  }
  const sqlitePath = process.env.AUTH_SQLITE_PATH || "./auth.sqlite";
  return new Database(sqlitePath);
}

async function sendEmail(to: string, subject: string, html: string, text: string) {
  if (process.env.SMTP_HOST) {
    const transporter = nodemailer.createTransport({
      host: process.env.SMTP_HOST,
      port: Number(process.env.SMTP_PORT || 587),
      secure: Number(process.env.SMTP_PORT || 587) === 465,
      auth: process.env.SMTP_USER
        ? { user: process.env.SMTP_USER, pass: process.env.SMTP_PASS }
        : undefined,
    });
    await transporter.sendMail({
      from: process.env.SMTP_FROM || "noreply@insightforge.local",
      to,
      subject,
      text,
      html,
    });
    return;
  }
  // Dev fallback: log link so local verification works without paid SMTP
  console.info(`\n[InsightForge Email] To: ${to}\nSubject: ${subject}\n${text}\n`);
}

const allowedDomains = (process.env.ALLOWED_EMAIL_DOMAINS || "")
  .split(",")
  .map((d) => d.trim().toLowerCase())
  .filter(Boolean);

export const auth = betterAuth({
  database: createAuthDatabase(),
  secret: process.env.BETTER_AUTH_SECRET || "dev-secret-change-me-at-least-32-characters-long",
  baseURL: process.env.BETTER_AUTH_URL || "http://localhost:3000",
  emailAndPassword: {
    enabled: true,
    requireEmailVerification: true,
    async sendResetPassword({ user, url }) {
      await sendEmail(
        user.email,
        "Reset your InsightForge password",
        `<p>Click <a href="${url}">here</a> to reset your password.</p>`,
        `Reset your InsightForge password: ${url}`
      );
    },
  },
  emailVerification: {
    sendOnSignUp: true,
    autoSignInAfterVerification: true,
    async sendVerificationEmail({ user, url }) {
      await sendEmail(
        user.email,
        "Verify your InsightForge email address",
        `<p>Welcome to InsightForge! Please <a href="${url}">verify your email</a> to continue.</p>`,
        `Verify your InsightForge email address: ${url}`
      );
    },
  },
  socialProviders:
    process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET
      ? {
          google: {
            clientId: process.env.GOOGLE_CLIENT_ID,
            clientSecret: process.env.GOOGLE_CLIENT_SECRET,
          },
        }
      : undefined,
  databaseHooks: {
    user: {
      create: {
        before: async (user) => {
          if (allowedDomains.length > 0) {
            const domain = user.email.split("@")[1]?.toLowerCase() || "";
            if (!allowedDomains.includes(domain)) {
              throw new Error(`Signups are restricted to: ${allowedDomains.join(", ")}`);
            }
          }
          return { data: user };
        },
      },
    },
  },
  plugins: [
    jwt({
      jwks: {
        keyPairConfig: {
          alg: "RS256",
        },
      },
      jwt: {
        issuer: process.env.BETTER_AUTH_URL || "http://localhost:3000",
        audience: process.env.BETTER_AUTH_URL || "http://localhost:3000",
        expirationTime: "15m",
        definePayload: ({ user }) => ({
          sub: user.id,
          email: user.email,
          name: user.name,
          emailVerified: user.emailVerified,
        }),
      },
    }),
  ],
});
