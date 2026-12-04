import { useEffect, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, Radio, Wallet } from "lucide-react";
import { api, message, native } from "./native";
import { Button, Input, Panel } from "./ui";
import { displayTime, money, type PaperAccount } from "./researchTypes";
export function PaperTrading({
  project,
  connected,
}: {
  project: string;
  connected: boolean;
}) {
  const base = "/projects/" + project + "/paper";
  const [account, setAccount] = useState<PaperAccount | null>(null),
    [market, setMarket] = useState(""),
    [quantity, setQuantity] = useState("5"),
    [busy, setBusy] = useState(""),
    [error, setError] = useState(""),
    [now, setNow] = useState(Date.now);
  useEffect(() => {
    let active = true;
    if (native && connected)
      void api<PaperAccount>(base)
        .then((v) => {
          if (active) {
            setAccount(v);
            setError("");
          }
        })
        .catch((e) => {
          if (active) setError(message(e));
        });
    return () => {
      active = false;
    };
  }, [base, connected]);
  const quote = account?.quote;
  useEffect(() => {
    if (!quote || quote.used) return;
    setNow(Date.now());
    const timer = window.setTimeout(
      () => setNow(Date.now()),
      Math.max(0, Date.parse(quote.expires_at) - Date.now() + 30),
    );
    return () => clearTimeout(timer);
  }, [quote]);
  async function action(
    which: "enable" | "disable" | "quote" | "buy" | "sell",
  ) {
    setBusy(which);
    setError("");
    try {
      const body =
        which === "quote"
          ? { action: which, market: market.trim() }
          : which === "buy" || which === "sell"
            ? {
                action: which,
                market: quote?.market,
                quote_id: quote?.id,
                quantity: Number(quantity),
              }
            : { action: which };
      const next = await api<PaperAccount>(base, body);
      setAccount(next);
      if (which === "quote" && next.quote) {
        setQuantity(String(next.quote.min_quantity));
        setNow(Date.now());
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy("");
    }
  }
  const locked = !connected || !!busy,
    expired = !!quote && Date.parse(quote.expires_at) <= now;
  const shares = Number(quantity),
    canTrade =
      !locked &&
      !!quote &&
      !quote.used &&
      !expired &&
      Number.isInteger(shares) &&
      shares >= quote.min_quantity;
  const held =
    account?.positions.find((v) => v.market === quote?.market)?.quantity ?? 0;
  return (
    <section className="research-section">
      <header className="research-section-head">
        <h2>Paper trading</h2>
        {account?.enabled && (
          <Button disabled={locked} onClick={() => action("disable")}>
            Disable simulation
          </Button>
        )}
      </header>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {native && connected && !account && !error ? (
        <p className="secondary" role="status">
          Loading paper account…
        </p>
      ) : !account?.enabled ? (
        <Panel className="research-blank">
          <Wallet aria-hidden="true" />
          <h3>Simulation is off</h3>
          <p>Enable a paper account to simulate fills against public prices.</p>
          <Button
            disabled={locked || !account}
            onClick={() => action("enable")}
          >
            {busy === "enable" ? "Enabling…" : "Enable paper trading"}
          </Button>
        </Panel>
      ) : (
        <>
          <Panel className="paper-balance">
            <span>Simulated cash</span>
            <strong>{money(account.cash)}</strong>
          </Panel>
          <h3>Public quote</h3>
          <form
            className="paper-form"
            onSubmit={(e) => {
              e.preventDefault();
              void action("quote");
            }}
          >
            <label>
              Market slug (optional)
              <Input
                maxLength={200}
                value={market}
                onChange={(e) => setMarket(e.target.value)}
                placeholder="Market slug"
                aria-describedby="market-discovery"
              />
            </label>
            <Button type="submit" disabled={locked}>
              <Radio />
              {busy === "quote" ? "Fetching…" : "Fetch public quote"}
            </Button>
          </form>
          <p className="paper-limit" id="market-discovery">
            Leave the slug blank to find an active market.
          </p>
          {quote && (
            <Panel className="paper-quote">
              <div className="row spread">
                <h3>{quote.title}</h3>
                <small>YES · {displayTime(quote.observed_at)}</small>
              </div>
              <dl className="paper-prices">
                <div>
                  <dt>Bid</dt>
                  <dd>{quote.bid === null ? "—" : money(quote.bid)}</dd>
                </div>
                <div>
                  <dt>Ask</dt>
                  <dd>{quote.ask === null ? "—" : money(quote.ask)}</dd>
                </div>
                <div>
                  <dt>Shares held</dt>
                  <dd>{held}</dd>
                </div>
              </dl>
              <p className="paper-limit">
                Minimum {quote.min_quantity} shares per fill. Available to buy:{" "}
                {Math.min(
                  quote.ask_size,
                  quote.ask ? Math.floor(account.cash / quote.ask) : 0,
                ).toLocaleString()}{" "}
                shares before fees. Available to sell:{" "}
                {Math.min(held, quote.bid_size).toLocaleString()} shares.
              </p>
              <div className="paper-form">
                <label>
                  Shares
                  <Input
                    type="number"
                    min={quote.min_quantity}
                    step="1"
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                  />
                </label>
                <Button
                  disabled={
                    !canTrade ||
                    quote.ask === null ||
                    shares > quote.ask_size ||
                    shares * (quote.ask ?? 0) > account.cash
                  }
                  onClick={() => action("buy")}
                >
                  <ArrowDownLeft />
                  Simulate buy
                </Button>
                <Button
                  disabled={
                    !canTrade ||
                    quote.bid === null ||
                    shares > quote.bid_size ||
                    shares > held
                  }
                  onClick={() => action("sell")}
                >
                  <ArrowUpRight />
                  Simulate sell
                </Button>
              </div>
              {(quote.used || expired) && (
                <p role="status">
                  Fetch a fresh quote to simulate another fill.
                </p>
              )}
            </Panel>
          )}
          {account.positions.length > 0 && (
            <>
              <h3>Open positions</h3>
              <div className="research-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Market</th>
                      <th>Shares</th>
                    </tr>
                  </thead>
                  <tbody>
                    {account.positions.map((p) => (
                      <tr key={p.market}>
                        <td>{p.market}</td>
                        <td>{p.quantity}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {account.fills.length > 0 && (
            <>
              <h3>Simulated fills</h3>
              <div className="research-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Market</th>
                      <th>Side</th>
                      <th>Shares</th>
                      <th>Price</th>
                      <th>Fee</th>
                    </tr>
                  </thead>
                  <tbody>
                    {account.fills.map((f) => (
                      <tr key={f.id}>
                        <td>{displayTime(f.at)}</td>
                        <td>{f.market}</td>
                        <td>{f.side}</td>
                        <td>{f.quantity}</td>
                        <td>{money(f.price)}</td>
                        <td>{money(f.fee)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
