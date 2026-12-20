"use client";
import { Component, type ReactNode } from "react";

/** Keeps one section's failure from blanking the whole page: the rest still renders, and the section says what broke. */
export default class Safe extends Component<{ name: string; children: ReactNode }, { err: string }> {
  state = { err: "" };
  static getDerivedStateFromError(e: unknown) { return { err: e instanceof Error ? e.message : String(e) }; }
  componentDidCatch(e: unknown) { console.error(`[${this.props.name}]`, e); }
  render() {
    if (this.state.err) return <div className="notice warn" role="status">The {this.props.name} section couldn&apos;t be shown ({this.state.err}). The rest of the review is below.</div>;
    return this.props.children;
  }
}
