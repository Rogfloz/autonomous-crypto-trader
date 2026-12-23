// Keep aligned with artifacts/crypto-terminal/paper_schema.sql.
// Declared here so future development schema reconciliation preserves the ledger.
import { sql } from "drizzle-orm";
import { pgTable, integer, bigint, text, doublePrecision as double, check, uniqueIndex } from "drizzle-orm/pg-core";
export const paperAccount=pgTable("ajs_account",{id:integer("id").primaryKey(),cash:double("cash").notNull()},
 t=>[check("ajs_account_id_check",sql`${t.id}=1`)]);
export const paperTrades=pgTable("ajs_trades",{
 id:bigint("id",{mode:"number"}).primaryKey().generatedByDefaultAsIdentity(),
 symbol:text("symbol"),exchange:text("exchange"),entry:double("entry"),quantity:double("quantity"),
 stopLoss:double("stop_loss"),takeProfit:double("take_profit"),openedAt:double("opened_at"),
 reasoning:text("reasoning"),exit:double("exit"),closedAt:double("closed_at"),realized:double("realized")
},t=>[uniqueIndex("ajs_one_position").on(t.symbol,t.exchange).where(sql`${t.closedAt} IS NULL`)]);
export const paperSignals=pgTable("ajs_signals",{
 key:text("key").primaryKey(),payload:text("payload"),
 createdSeq:bigint("created_seq",{mode:"number"}).generatedByDefaultAsIdentity()
});
export const paperEquity=pgTable("ajs_equity",{time:double("time"),value:double("value")});
export const paperSettings=pgTable("ajs_pilot_settings",{key:text("key").primaryKey(),value:text("value").notNull()});
export const paperCommissionState=pgTable("ajs_commission_state",{
 id:integer("id").primaryKey(),highWater:double("high_water").notNull(),fees:double("fees").notNull()
},t=>[check("ajs_commission_state_id_check",sql`${t.id}=1`)]);
export const paperCommissionEvents=pgTable("ajs_commission_events",{
 lastTradeId:bigint("last_trade_id",{mode:"number"}).primaryKey(),settledAt:double("settled_at"),
 cumulativeProfit:double("cumulative_profit"),highWaterBefore:double("high_water_before"),
 highWaterAfter:double("high_water_after"),newProfit:double("new_profit"),fee:double("fee")
});
export const paperMigrations=pgTable("ajs_migrations",{
 name:text("name").primaryKey(),completedAt:double("completed_at"),manifest:text("manifest").notNull()
});
export const paperCommands=pgTable("ajs_commands",{
 id:text("id").primaryKey(),kind:text("kind").notNull(),payload:text("payload").notNull(),
 createdAt:double("created_at").notNull(),completedAt:double("completed_at"),result:text("result"),error:text("error")
});
export const paperFills=pgTable("ajs_fills",{key:text("key").primaryKey(),createdAt:double("created_at").notNull()});
