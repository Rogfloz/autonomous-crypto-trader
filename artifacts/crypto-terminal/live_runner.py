"""Opt-in single-market spot executor. Never started by the web application."""
import argparse
import json
import os
import sqlite3
import time
import fcntl
import math
from pathlib import Path
import ccxt
from market import PERIODS, executable
from catalog import supported_symbols, quote_for
from execution import EXCHANGES, private_client, validate_account, plan_order, preview_coinbase
from engine import get_engine
from signals import analysis_candles

def main():
    raise SystemExit("Real-money trading is disabled in this paper-only build.")
    parser=argparse.ArgumentParser(description="REAL FUNDS: spot long-only AI trading. Requires exchange trading-only keys, no withdrawal permission.")
    parser.add_argument("--exchange",choices=EXCHANGES,default="coinbase")
    parser.add_argument("--symbol",help="Active spot pair: Coinbase BTC/USD; Binance/Bybit BTC/USDT")
    parser.add_argument("--timeframe",choices=PERIODS,default="15m")
    parser.add_argument("--budget",type=float,default=25)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--arm-real-orders",action="store_true")
    mode.add_argument("--check-connection",action="store_true")
    mode.add_argument("--preview",action="store_true")
    parser.add_argument("--max-orders",type=int,default=10,help="Stop opening positions after this many orders; protective exits continue")
    args=parser.parse_args()
    if not 10<=args.budget<=1000 or not 1<=args.max_orders<=100:
        parser.error("Budget must be 10–1000 quote units and max-orders 1–100.")
    args.symbol = args.symbol or "BTC/" + quote_for(args.exchange)
    client=private_client(args.exchange)
    balances=validate_account(client,require_trade=args.arm_real_orders)
    if args.check_connection:
        print("Read-only connection verified. View permission works; Transfer disabled for Coinbase. No orders sent.",flush=True)
        return
    client.load_markets()
    if args.symbol not in supported_symbols(client.markets, quote_for(args.exchange)):
        parser.error("Symbol must be an active supported spot pair on the selected exchange.")
    if args.timeframe not in client.timeframes:
        parser.error("Unsupported exchange timeframe. Coinbase supports 6h, not 4h.")
    engine=get_engine()
    market=engine.market
    if args.preview:
        snap=market.snapshot(args.exchange,args.symbol,args.timeframe)
        if not executable(snap):
            raise ValueError("Live quotes required for an order preview")
        plan=plan_order(client,args.symbol,"buy",snap["ticker"]["last"],args.budget,balances)
        preview_coinbase(client,plan)
        print("Coinbase accepted the BUY order preview. No order was placed; execution is not armed.",flush=True)
        return
    path=Path(__file__).parent/"data"
    path.mkdir(exist_ok=True)
    runner_lock=(path/"live.lock").open("a")
    try:
        fcntl.flock(runner_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("A live runner is already active; refusing concurrent execution")
    db=sqlite3.connect(path/"live.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT)")
    def read(key,default=None):
        row=db.execute("SELECT value FROM state WHERE key=?",(key,)).fetchone()
        return json.loads(row[0]) if row else default
    def save(key,value):
        db.execute("INSERT OR REPLACE INTO state VALUES(?,?)",(key,json.dumps(value)))
        db.commit()
    # Do not retry unknown exchange outcomes. Manual reconciliation required.
    if read("pending"):
        raise RuntimeError("Pending/uncertain previous order. Reconcile live.sqlite3 against the exchange before restarting.")
    account_key=f"{args.exchange}:{args.symbol}"
    orders_sent=0
    # Do not abandon a position from another pair when restarting with new args.
    for key,value in db.execute("SELECT key,value FROM state"):
        record=json.loads(value)
        if key != account_key and isinstance(record,dict) and record.get("quantity",0)>0:
            raise RuntimeError("A different market has an open position. Resume that market first.")
    print("LIVE ARMED: real funds at risk. Stops are software-monitored, not guaranteed. Keep this process running.",flush=True)
    while True:
        snap=market.snapshot(args.exchange,args.symbol,args.timeframe)
        if not executable(snap):
            print("Market unavailable; execution blocked.",flush=True)
            time.sleep(15)
            continue
        price=snap["ticker"]["last"]
        position=read(account_key)
        action=None
        signal=None
        reason=""
        if position and (price<=position["stop_loss"] or price>=position["take_profit"]):
            action="sell"
            reason="Protective exit"
        elif orders_sent < args.max_orders or position:
            try:
                closed=analysis_candles(snap,args.timeframe)
            except ValueError as exc:
                print(f"Analysis paused: {exc}",flush=True)
                time.sleep(8)
                continue
            bar=f"{account_key}:{args.timeframe}:{int(closed.iloc[-1].time)}"
            if read("bar")!=bar:
                save("bar",bar)
                # Reuse the persisted closed-bar signal consumed by the paper bot.
                # SQLite claims prevent the two processes generating different decisions.
                signal=engine.analyze(args.exchange,args.symbol,args.timeframe)
                save("latest_signal",signal)
                if signal["confidence_score"]>75:
                    if signal["action"]=="BUY" and not position and orders_sent < args.max_orders: action="buy"
                    if signal["action"]=="SELL" and position: action="sell"
                reason=signal["reasoning"]
        if action:
            fresh=market.snapshot(args.exchange,args.symbol,args.timeframe)
            if not executable(fresh):
                time.sleep(8)
                continue
            price=fresh["ticker"]["last"]
            if action=="buy" and not signal["stop_loss"]<price<signal["take_profit"]:
                continue
            balances=validate_account(client)
            plan=plan_order(client,args.symbol,action,price,args.budget,balances,position)
            if client.id == "coinbase":
                preview_coinbase(client,plan)
            save("pending",dict(symbol=args.symbol,exchange=args.exchange,action=action,
                                amount=plan["amount"],client_order_id=plan["params"]["clientOrderId"],time=time.time()))
            # A timeout leaves pending intact; no blind retries.
            order=client.create_order(**plan)
            if not order.get("id"):
                raise RuntimeError("Missing exchange order ID. Reconciliation required.")
            for attempt in range(10):
                order=client.fetch_order(order["id"],args.symbol)
                if order.get("status") in ("closed","canceled","rejected","expired"):
                    break
                time.sleep(2)
            if order.get("status")!="closed" or not order.get("filled"):
                raise RuntimeError("Order not fully reconciled. Check exchange; automatic execution halted.")
            filled=float(order["filled"])
            average=float(order.get("average") or 0)
            if not math.isfinite(average) or not math.isfinite(filled) or average<=0 or filled<=0:
                raise RuntimeError("Invalid fill data; reconciliation required")
            fees=order.get("fees") or ([order["fee"]] if order.get("fee") else [])
            base_fee=sum(float(f.get("cost") or 0) for f in fees if f.get("currency")==args.symbol.split("/")[0])
            updates={}
            if action=="buy":
                updates[account_key]=dict(quantity=filled-base_fee,entry=average,stop_loss=signal["stop_loss"],take_profit=signal["take_profit"],reasoning=reason,fees=fees)
            else:
                remaining=max(0,position["quantity"]-filled-base_fee)
                updates[account_key]=dict(position,quantity=remaining) if remaining>0 else None
            updates[f"order:{order['id']}"]=dict(order_id=order["id"],exchange=args.exchange,symbol=args.symbol,action=action,filled=filled,average=average,fees=fees,time=time.time(),reasoning=reason)
            updates["pending"]=None
            with db:
                db.executemany("INSERT OR REPLACE INTO state VALUES(?,?)",[(k,json.dumps(v)) for k,v in updates.items()])
            orders_sent+=1
            print(f"Confirmed {action} fill. Exchange order recorded.",flush=True)
        if orders_sent>=args.max_orders and not read(account_key):
            print("Order limit reached; no open bot position. Runner stopped.",flush=True)
            return
        time.sleep(8)

if __name__=="__main__":
    try:
        main()
    except (Exception,KeyboardInterrupt) as exc:
        print(f"Runner stopped ({type(exc).__name__}). No automatic retry. Check credentials, permissions and pending orders; details withheld for security.",flush=True)
        raise SystemExit(1) from None
