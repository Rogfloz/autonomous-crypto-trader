import { pgTable, text, bigint, doublePrecision, primaryKey } from "drizzle-orm/pg-core";
export const labBars=pgTable("ajs_lab_bars",{
 symbol:text("symbol").notNull(),time:bigint("time",{mode:"number"}).notNull(),payload:text("payload").notNull()
},t=>[primaryKey({columns:[t.symbol,t.time]})]);
export const labObservations=pgTable("ajs_lab_observations",{
 symbol:text("symbol").notNull(),time:doublePrecision("time").notNull(),payload:text("payload").notNull()
},t=>[primaryKey({columns:[t.symbol,t.time]})]);
export const labModels=pgTable("ajs_lab_models",{id:text("id").primaryKey(),payload:text("payload").notNull()});
export const labJobs=pgTable("ajs_lab_jobs",{id:text("id").primaryKey(),payload:text("payload").notNull()});
export const labDecisions=pgTable("ajs_lab_decisions",{id:text("id").primaryKey(),payload:text("payload").notNull()});
