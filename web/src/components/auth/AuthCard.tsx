// What: the card that frames the sign-in and sign-up forms.

import { Title } from "@mantine/core";
import type { ReactNode } from "react";

import classes from "./auth.module.css";

export interface AuthCardProps {
  title: string;
  lead: string;
  children: ReactNode;
  footer?: ReactNode;
}

export function AuthCard({ title, lead, children, footer }: AuthCardProps) {
  return (
    <div className={classes.card}>
      <Title order={1} size="h2" className={classes.title}>
        {title}
      </Title>
      <p className={classes.lead}>{lead}</p>
      {children}
      {footer ? <p className={classes.footer}>{footer}</p> : null}
    </div>
  );
}
