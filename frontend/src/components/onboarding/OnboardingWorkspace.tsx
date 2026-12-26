"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  FileText,
  History,
  Layers,
  Lock,
  Network,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
  Tags,
} from "lucide-react";

import { AppShell } from "@/components/layout";
import { onboardingApi, OnboardingApiError } from "@/lib/onboarding-api";
import { PLATFORM_ROUTES } from "@/lib/routes";
import { SMART_ONBOARDING_SETTINGS_ENTRY } from "@/lib/settings-navigation";
import type {
  ActivationReadinessResponse,
  OfficialCatalogEntry,
  OrganizationDetail,
  OrganizationSummary,
  SemanticSearchHit,
  SystemReadinessResponse,
} from "@/types/onboarding";

const STAGES = [
  { num: 0, key: "intake", label: "الاستلام", icon: FileText },
  { num: 1, key: "connection", label: "الاتصال", icon: Database },
  { num: 2, key: "discovery", label: "الاكتشاف الحتمي", icon: Sparkles },
  { num: 3, key: "domains", label: "النطاقات", icon: Layers },
  { num: 4, key: "concepts", label: "المفاهيم", icon: Tags },
  { num: 5, key: "relationships", label: "العلاقات", icon: Network },
  { num: 6, key: "activation", label: "التفعيل والكتالوج", icon: ShieldCheck },
  { num: 7, key: "monitoring", label: "المتابعة", icon: Activity },
  { num: 8, key: "schema", label: "المزامنة", icon: AlertTriangle },
] as const;

const DEFAULT_OPERATOR = "مشغل التهيئة";

function statusBadge(status: string) {
  const map: Record<string, string> = {
    approved: "bg-emerald-50 text-emerald-800 border-emerald-300 font-semibold",
    active: "bg-emerald-50 text-emerald-800 border-emerald-300 font-semibold",
    healthy: "bg-emerald-50 text-emerald-800 border-emerald-300 font-semibold",
    connected: "bg-emerald-50 text-emerald-800 border-emerald-300 font-semibold",
    synced: "bg-emerald-50 text-emerald-800 border-emerald-300 font-semibold",
    pending: "bg-amber-50 text-amber-800 border-amber-300 font-semibold",
    escalated: "bg-orange-50 text-orange-800 border-orange-300 font-semibold",
    drift_detected: "bg-orange-50 text-orange-800 border-orange-300 font-semibold",
    rejected: "bg-rose-50 text-rose-800 border-rose-300 font-semibold",
  };
  return map[status] ?? "bg-slate-100 text-slate-700 border-slate-300 font-semibold";
}

export function OnboardingWorkspace() {
  const [operatorName, setOperatorName] = useState(DEFAULT_OPERATOR);
  const [orgs, setOrgs] = useState<OrganizationSummary[]>([]);
  const [selectedOrg, setSelectedOrg] = useState<OrganizationDetail | null>(null);
  const [activeStage, setActiveStage] = useState<string>("intake");
  const [viewMode, setViewMode] = useState<"simple" | "advanced">("simple");
  const [sysReadiness, setSysReadiness] = useState<SystemReadinessResponse | null>(null);
  const [autoSteps, setAutoSteps] = useState<Array<{ step: string; status: string; message: string }>>([]);
  const [autoWarnings, setAutoWarnings] = useState<string[]>([]);
  const [progressPercent, setProgressPercent] = useState<number>(0);
  const [progressLabel, setProgressLabel] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);


  // حقول المرحلة 1
  const [srcName, setSrcName] = useState("قاعدة البيانات الرئيسية");
  const [srcEngine, setSrcEngine] = useState("postgresql");
  const [srcHost, setSrcHost] = useState("localhost");
  const [srcPort, setSrcPort] = useState("5433");
  const [srcDb, setSrcDb] = useState("university");
  const [srcSchema, setSrcSchema] = useState("public");
  const [srcUser, setSrcUser] = useState("bayan_reader");
  const [ephemeralPasswords, setEphemeralPasswords] = useState<Record<string, string>>({});

  // حقول المرحلة 2 والذكاء الاصطناعي الاختياري
  const [approveExternalAI, setApproveExternalAI] = useState(true);
  const [discoverySourceIds, setDiscoverySourceIds] = useState<string[]>([]);
  const [monitorSourceIds, setMonitorSourceIds] = useState<string[]>([]);

  // حقول المرحلة 3 (دمج ونقل)
  const [moveTableRef, setMoveTableRef] = useState("");
  const [moveTargetDomainId, setMoveTargetDomainId] = useState("");
  const [mergeSelectedIds, setMergeSelectedIds] = useState<string[]>([]);
  const [mergeNameAr, setMergeNameAr] = useState("");

  // حقول المرحلة 5 (إضافة علاقة يدوية/مركبة)
  const [relSourceCol, setRelSourceCol] = useState("");
  const [relTargetCol, setRelTargetCol] = useState("");
  const [relLabel, setRelLabel] = useState("");
  const [relCardinality, setRelCardinality] = useState("many_to_one");

  // حقول المرحلة 6 (الجاهزية، الكتالوج المعتمد، والبحث الدلالي)
  const [readiness, setReadiness] = useState<ActivationReadinessResponse | null>(null);
  const [handoverNote, setHandoverNote] = useState("جاهز للتسليم عبر Catalog v2 وفهرس pgvector.");
  const [catalogEntries, setCatalogEntries] = useState<OfficialCatalogEntry[]>([]);
  const [searchQuery, setSearchQuery] = useState("الطلاب والرسوم");
  const [searchHits, setSearchHits] = useState<SemanticSearchHit[]>([]);

  // حقول إعادة تعيين المراحل
  const [resetTarget, setResetTarget] = useState("domains");
  const [resetReason, setResetReason] = useState("مراجعة التصنيف الدلالي");
  // الجيل الجديد: حالة الفهرسة الذكية ببطاقات الجداول المدمجة (خلفية)
  const [smartStatus, setSmartStatus] = useState<Awaited<ReturnType<typeof onboardingApi.getSmartIndexStatus>> | null>(null);
  const [cardFilter, setCardFilter] = useState("");
  const [startingSmart, setStartingSmart] = useState(false);

  const fetchSmartStatus = useCallback(async (orgId: string) => {
    try {
      const st = await onboardingApi.getSmartIndexStatus(orgId);
      setSmartStatus(st);
      return st;
    } catch {
      return null;
    }
  }, []);

  const runSmartIndex = useCallback(async () => {
    if (!selectedOrg) return;
    setStartingSmart(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const started = await onboardingApi.startSmartIndex(selectedOrg.id, {
        use_ai: true,
        active_tables_only: true,
        purge_retired: true,
      });
      setSmartStatus((prev) => ({
        ...(prev ?? {
          cards: [],
          pgvector_enabled: true,
          state_backend: "postgres",
          organization_status: selectedOrg.status,
        }),
        ...started,
      }));
      setInfoMsg("بدأت الفهرسة الذكية ببطاقات الجداول في الخلفية؛ سيتحدث الشريط تلقائياً.");
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "تعذر بدء الفهرسة الذكية.");
    } finally {
      setStartingSmart(false);
    }
  }, [selectedOrg]);

  const refreshList = useCallback(async () => {
    try {
      setOrgs(await onboardingApi.listOrganizations(false));
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "تعذر الاتصال بخادم التهيئة.");
    }
  }, []);

  const loadOrganization = useCallback(async (orgId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const detail = await onboardingApi.getOrganization(orgId);
      setSelectedOrg(detail);
      setActiveStage(detail.current_phase || "intake");
      const readyData = await onboardingApi.getActivationReadiness(orgId);
      setReadiness(readyData);
      if (detail.status === "active") {
        const cat = await onboardingApi.getOfficialCatalog(orgId);
        setCatalogEntries(cat);
      } else {
        setCatalogEntries([]);
      }
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "تعذر تحميل بيانات المؤسسة.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const sr = await onboardingApi.getSystemReadiness();
        if (active) setSysReadiness(sr);
      } catch {
        // غير حرج
      }
      try {
        let list = await onboardingApi.listOrganizations(false);
        if (list.length === 0) {
          try {
            const boot = await onboardingApi.bootstrapCurrent();
            list = await onboardingApi.listOrganizations(false);
            if (active && boot.organization) {
              setOrgs(list);
              setSelectedOrg(boot.organization);
              setActiveStage(boot.organization.current_phase || "connection");
              const readyData = await onboardingApi.getActivationReadiness(boot.organization.id);
              if (active) setReadiness(readyData);
              if (boot.organization.status === "active") {
                const cat = await onboardingApi.getOfficialCatalog(boot.organization.id);
                if (active) setCatalogEntries(cat);
              }
              return;
            }
          } catch {
            // قد يكون المستخدم مدير منصة وليس مسؤول مؤسسة
          }
        }
        if (active) {
          setOrgs(list);
          if (list.length > 0) {
            await loadOrganization(list[0].id);
          }
        }
      } catch (err) {
        if (active) {
          setErrorMsg(err instanceof OnboardingApiError ? err.message : "تعذر الاتصال بخادم التهيئة.");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [loadOrganization]);

  useEffect(() => {
    if (!selectedOrg?.id) {
      setSmartStatus(null);
      return;
    }
    void fetchSmartStatus(selectedOrg.id);
  }, [selectedOrg?.id, fetchSmartStatus]);

  useEffect(() => {
    if (!selectedOrg?.id || smartStatus?.status !== "running") return;
    const orgId = selectedOrg.id;
    const timer = window.setInterval(() => {
      void (async () => {
        const st = await fetchSmartStatus(orgId);
        if (st && st.status === "completed") {
          setInfoMsg(
            `اكتملت الفهرسة الذكية: ${st.cards_indexed} بطاقة جدول جاهزة لوكيل SQL` +
              (st.retired_cleaned > 0 ? ` (وتم تنظيف ${st.retired_cleaned} سجلاً قديماً).` : ".")
          );
          await loadOrganization(orgId);
        } else if (st && st.status === "failed") {
          setErrorMsg(st.error || "تعثر إكمال الفهرسة الذكية.");
        }
      })();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selectedOrg?.id, smartStatus?.status, fetchSmartStatus, loadOrganization]);

  useEffect(() => {
    if (!selectedOrg) {
      setDiscoverySourceIds([]);
      setMonitorSourceIds([]);
      return;
    }
    setDiscoverySourceIds((current) => {
      const availableIds = new Set(selectedOrg.data_sources.map((source) => source.id));
      const validCurrent = current.filter((sourceId) => availableIds.has(sourceId));
      if (validCurrent.length > 0) return validCurrent;
      const connectedIds = selectedOrg.data_sources
        .filter((source) => source.status === "connected")
        .map((source) => source.id);
      return connectedIds.length > 0 ? connectedIds : selectedOrg.data_sources.map((source) => source.id);
    });
    setMonitorSourceIds((current) => {
      const availableIds = new Set(selectedOrg.data_sources.map((source) => source.id));
      const validCurrent = current.filter((sourceId) => availableIds.has(sourceId));
      if (validCurrent.length > 0) return validCurrent;
      const connectedIds = selectedOrg.data_sources
        .filter((source) => source.status === "connected")
        .map((source) => source.id);
      return connectedIds.length > 0 ? connectedIds : selectedOrg.data_sources.map((source) => source.id);
    });
  }, [selectedOrg]);

  const runAction = async (label: string, fn: () => Promise<OrganizationDetail | void>) => {
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await fn();
      if (res && typeof res === "object" && "id" in res) {
        setSelectedOrg(res);
        setActiveStage(res.current_phase || activeStage);
        const readyData = await onboardingApi.getActivationReadiness(res.id);
        setReadiness(readyData);
        if (res.status === "active") {
          setCatalogEntries(await onboardingApi.getOfficialCatalog(res.id));
        }
      } else if (selectedOrg) {
        await loadOrganization(selectedOrg.id);
      }
      await refreshList();
      setInfoMsg(label);
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "فشل تنفيذ العملية.");
    } finally {
      setBusy(false);
    }
  };

  const runSimpleAutoAnalyze = async () => {
    if (!selectedOrg) return;
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    setAutoWarnings([]);
    setAutoSteps([]);
    const stepsLog: Array<{ step: string; status: string; message: string }> = [];
    const warningsLog: string[] = [];
    const pushStep = (step: string, message: string, pct: number) => {
      stepsLog.push({ step, status: "done", message });
      setAutoSteps([...stepsLog]);
      setProgressPercent(pct);
    };

    try {
      let current = selectedOrg;
      const orgId = current.id;

      // 1. اعتماد الاستلام
      if (!current.intake.approved) {
        setProgressPercent(10);
        setProgressLabel("الخطوة 1/6: اعتماد ملف المؤسسة...");
        current = await onboardingApi.approveIntake(orgId, operatorName);
        setSelectedOrg(current);
        pushStep("intake", "تم اعتماد ملف المؤسسة.", 15);
      } else {
        setProgressPercent(15);
      }

      // 2. اختبار الاتصال بالمصادر
      setProgressLabel("الخطوة 2/6: اختبار الاتصال بقاعدة البيانات (قراءة فقط)...");
      let tested = 0;
      for (const src of current.data_sources) {
        if (src.status !== "connected") {
          const tRes = await onboardingApi.testSource(orgId, src.id, {
            operator_name: operatorName,
            password: ephemeralPasswords[src.id] ?? "",
          });
          current = tRes.organization;
          setSelectedOrg(current);
          tested += 1;
        }
      }
      pushStep(
        "connection",
        tested > 0 ? `تم التحقق من اتصال ${tested} مصدر بيانات.` : "مصدر البيانات متصل وجاهز.",
        30
      );

      // 3. الاكتشاف الفيزيائي السريع (Bulk Metadata)
      setProgressLabel("الخطوة 3/6: اكتشاف الجداول والأعمدة والعلاقات الفيزيائية...");
      const connectedIds = current.data_sources
        .filter((s) => s.status === "connected")
        .map((s) => s.id);
      const selectedPasswords = Object.fromEntries(
        connectedIds.map((sid) => [sid, ephemeralPasswords[sid] ?? ""])
      );
      current = await onboardingApi.startDiscovery(orgId, {
        operator_name: operatorName,
        passwords: selectedPasswords,
        source_ids: connectedIds,
        generate_ai_proposals: false,
        approve_external_ai: false,
      });
      setSelectedOrg(current);
      pushStep(
        "discovery",
        `تم اكتشاف ${current.physical_catalog.length} جدولاً ومشهداً.`,
        50
      );

      // 4. تصنيف النطاقات بالذكاء الاصطناعي (مع بديل حتمي عند تعذر النموذج)
      const canUseAI = sysReadiness?.ai_gateway?.provider !== "mock";
      setProgressLabel(
        canUseAI
          ? "الخطوة 4/6: تصنيف النطاقات الدلالية عبر النموذج اللغوي..."
          : "الخطوة 4/6: تصنيف النطاقات الدلالية..."
      );
      try {
        current = await onboardingApi.analyzeDomains(orgId, {
          operator_name: operatorName,
          use_ai: canUseAI,
          approve_external_ai: canUseAI,
        });
      } catch (err) {
        if (canUseAI) {
          warningsLog.push(
            `تعذر تصنيف النطاقات بالذكاء الاصطناعي (${err instanceof Error ? err.message : "خطأ مؤقت"})؛ تم استخدام التصنيف الحتمي.`
          );
          setAutoWarnings([...warningsLog]);
          current = await onboardingApi.analyzeDomains(orgId, {
            operator_name: operatorName,
            use_ai: false,
            approve_external_ai: false,
          });
        } else {
          throw err;
        }
      }
      setSelectedOrg(current);
      pushStep("domains", `تم تجهيز ${current.domains.length} نطاقاً دلالياً.`, 70);

      // 5. توليد المفاهيم العربية
      setProgressLabel(
        canUseAI
          ? "الخطوة 5/6: توليد المفاهيم والأوصاف العربية عبر النموذج اللغوي..."
          : "الخطوة 5/6: توليد المفاهيم والأوصاف العربية..."
      );
      try {
        current = await onboardingApi.generateConcepts(orgId, {
          operator_name: operatorName,
          regenerate: false,
          use_ai: canUseAI,
          approve_external_ai: canUseAI,
        });
      } catch (err) {
        if (canUseAI) {
          warningsLog.push(
            `تعذر توليد المفاهيم بالذكاء الاصطناعي (${err instanceof Error ? err.message : "خطأ مؤقت"})؛ تم استخدام التوصيف الحتمي.`
          );
          setAutoWarnings([...warningsLog]);
          current = await onboardingApi.generateConcepts(orgId, {
            operator_name: operatorName,
            regenerate: false,
            use_ai: false,
            approve_external_ai: false,
          });
        } else {
          throw err;
        }
      }
      setSelectedOrg(current);
      pushStep("concepts", `تم توليد ${current.concepts.length} مفهوماً عربياً.`, 86);

      // 6. تحليل العلاقات
      setProgressLabel("الخطوة 6/6: استخراج وتحليل العلاقات بين الجداول...");
      try {
        await onboardingApi.analyzeRelationships(orgId, {
          operator_name: operatorName,
          use_ai: canUseAI,
          approve_external_ai: canUseAI,
        });
      } catch (err) {
        if (canUseAI) {
          warningsLog.push(
            `استُخدم تحليل العلاقات الحتمي (${err instanceof Error ? err.message : "خطأ مؤقت"}).`
          );
          setAutoWarnings([...warningsLog]);
          await onboardingApi.analyzeRelationships(orgId, {
            operator_name: operatorName,
            use_ai: false,
            approve_external_ai: false,
          });
        } else {
          throw err;
        }
      }
      current = await onboardingApi.getOrganization(orgId);
      setSelectedOrg(current);
      const readyData = await onboardingApi.getActivationReadiness(orgId);
      setReadiness(readyData);
      pushStep("relationships", `تم استخراج ${current.relationships.length} علاقة بين الجداول.`, 100);
      setProgressLabel("اكتمل الفحص والاكتشاف والتحليل بنسبة 100%.");
      setInfoMsg("اكتمل الفحص والاكتشاف والتحليل بنجاح — يمكنك الآن اعتماد الكل وتفعيل وكيل SQL.");
      await refreshList();
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "فشل تنفيذ مرحلة الفحص والاكتشاف.");
      setProgressLabel("توقفت العملية عند المرحلة الحالية.");
    } finally {
      setBusy(false);
    }
  };

  const runSimpleAutoActivate = async () => {
    if (!selectedOrg) return;
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      setProgressPercent(35);
      setProgressLabel("اعتماد النطاقات والمفاهيم والعلاقات وبناء فهرس pgvector...");
      const res = await onboardingApi.autoActivate(selectedOrg.id, {
        operator_name: operatorName,
        handover_note: handoverNote,
      });
      setSelectedOrg(res.organization);
      setReadiness(res.readiness);
      setProgressPercent(85);
      setProgressLabel("تحديث كتالوج وكيل SQL المعتمد...");
      if (res.organization.status === "active") {
        setCatalogEntries(await onboardingApi.getOfficialCatalog(res.organization.id));
      }
      await refreshList();
      setProgressPercent(100);
      setProgressLabel("تم تفعيل وكيل SQL وفهرس pgvector بنجاح (100%).");
      setInfoMsg("تم اعتماد الكتالوج وتفعيل وكيل SQL وفهرس pgvector بنجاح.");
    } catch (err) {
      setErrorMsg(err instanceof OnboardingApiError ? err.message : "تعذر إكمال الاعتماد والتفعيل.");
    } finally {
      setBusy(false);
    }
  };

  const allColumns = useMemo(() => {
    if (!selectedOrg) return [];
    return selectedOrg.physical_catalog.flatMap((tbl) =>
      tbl.columns.map((col) => ({
        ref: col.object_ref,
        label: `${tbl.name}.${col.name} (${col.label_ar})`,
      }))
    );
  }, [selectedOrg]);

  return (
    <AppShell mode="chat" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <div className="space-y-6 p-6 text-[#0F172A]" dir="rtl">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 className="text-xl font-bold text-[#0A2342]">التهيئة الذكية وفهرسة قاعدة البيانات</h1>
            <p className="mt-1 text-sm text-slate-600">
              اكتشاف الجداول وتوليد المفاهيم العربية وبناء فهرس pgvector لتمكين وكيل SQL من الإجابة بدقة
            </p>
            {sysReadiness && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                <span className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-slate-700">
                  النموذج الفعّال: <strong className="text-[#0A2342]" dir="ltr">{sysReadiness.ai_gateway.model}</strong> ({sysReadiness.ai_gateway.provider})
                </span>
                <span
                  className={`rounded-full border px-2.5 py-0.5 font-semibold ${
                    sysReadiness.pgvector_enabled
                      ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                      : "border-amber-300 bg-amber-50 text-amber-800"
                  }`}
                >
                  {sysReadiness.pgvector_enabled ? "حفظ دائم: PostgreSQL + pgvector" : "وضع التطوير: ذاكرة مؤقتة"}
                </span>
              </div>
            )}
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-300 bg-slate-100 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setViewMode("simple")}
                className={`rounded-md px-3 py-1 font-semibold transition ${
                  viewMode === "simple"
                    ? "bg-[#007681] text-white shadow-sm"
                    : "text-slate-700 hover:text-[#0A2342]"
                }`}
              >
                الوضع السريع (3 خطوات)
              </button>
              <button
                type="button"
                onClick={() => setViewMode("advanced")}
                className={`rounded-md px-3 py-1 font-semibold transition ${
                  viewMode === "advanced"
                    ? "bg-[#0A2342] text-white shadow-sm"
                    : "text-slate-700 hover:text-[#0A2342]"
                }`}
              >
                الوضع المتقدم (0–8)
              </button>
            </div>
            <Link
              href="/admin"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0A2342] shadow-sm hover:bg-slate-50"
            >
              <ArrowRight className="h-3.5 w-3.5" />
              <span>رجوع إلى لوحة التحكم</span>
            </Link>
            <Link
              href="/settings/audit"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0A2342] shadow-sm hover:bg-slate-50"
            >
              <History className="h-3.5 w-3.5" />
              <span>سجل التدقيق</span>
            </Link>
            <button
              type="button"
              onClick={() => void refreshList()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#007681]/35 bg-[#EFFBFC] px-3 py-1.5 text-xs font-semibold text-[#004D54] hover:bg-[#CBF4F7]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>تحديث</span>
            </button>
          </div>
        </header>
        {/* شريط حالة البوابة والنظام */}
        <div className="rounded-xl border border-[#007681]/20 bg-[#EFFBFC] p-4 text-sm leading-7 text-[#004D54]">
          تُعرض ملفات مؤسستك فقط. إدارة المصادر والمشاهد لا تمنح حساب الإدارة صلاحية الاستعلام عن بيانات الموظفين.
        </div>

        {errorMsg && (
          <div className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-900">
            {errorMsg}
          </div>
        )}
        {infoMsg && (
          <div className="rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-900">
            {infoMsg}
          </div>
        )}

        {viewMode === "simple" && selectedOrg ? (
          <div className="space-y-5">
            {/* بطاقة الفهرسة الذكية بضغطة واحدة (بطاقات الجداول + تشغيل خلفي) */}
            <div className="rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-sm space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="inline-flex items-center gap-2 rounded-full bg-[#EFFBFC] border border-[#007681]/25 px-3 py-0.5 text-xs font-bold text-[#007681]">
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>الفهرسة الذكية ببطاقات الجداول (تلقائية في الخلفية)</span>
                  </div>
                  <h2 className="text-lg font-bold text-[#0A2342]">
                    {selectedOrg.name} ({selectedOrg.data_sources.length} مصدر بيانات)
                  </h2>
                  <p className="text-xs leading-6 text-slate-600 max-w-2xl">
                    بضغطة واحدة يكتشف النظام الجداول النشطة ذات البيانات فقط، يولّد بطاقة دلالية عربية مدمجة لكل جدول
                    (المعنى العربي + الأعمدة + علاقات JOIN + القيم المرجعية)، ينظّف أي سجلات قديمة، ويحدّث وكيل SQL فوراً.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={
                      startingSmart ||
                      smartStatus?.status === "running" ||
                      selectedOrg.data_sources.length === 0
                    }
                    onClick={() => void runSmartIndex()}
                    className="inline-flex items-center gap-2 rounded-xl bg-[#007681] px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D] disabled:opacity-40"
                  >
                    <Sparkles className="h-4 w-4" />
                    <span>
                      {smartStatus?.status === "running" || startingSmart
                        ? "جارٍ الفهرسة في الخلفية..."
                        : (smartStatus?.cards?.length ?? 0) > 0
                        ? "تحديث وإعادة الفهرسة الذكية"
                        : "تشغيل الفهرسة الذكية الآن"}
                    </span>
                  </button>
                  <Link
                    href="/"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[#0A2342] px-4 py-2.5 text-sm font-bold text-white hover:bg-[#133562]"
                  >
                    <span>جرّب السؤال في المحادثة</span>
                  </Link>
                </div>
              </div>

              {selectedOrg.data_sources.length === 0 && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                  لم يتم ربط قاعدة بيانات بعد. أضف قاعدة البيانات من{" "}
                  <Link href="/admin" className="underline font-bold">لوحة التحكم</Link>{" "}
                  أو من الوضع المتقدم.
                </div>
              )}

              {/* شريط التقدم الحي من الخادم */}
              {smartStatus && (smartStatus.status === "running" || smartStatus.progress_pct > 0) && (
                <div className="rounded-xl border border-[#007681]/25 bg-[#EFFBFC]/70 p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold text-[#0A2342]">
                    <span>{smartStatus.step_label || "جارٍ تنفيذ الفهرسة الذكية..."}</span>
                    <span className="num text-[#007681]">{smartStatus.progress_pct}%</span>
                  </div>
                  <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${
                        smartStatus.status === "failed"
                          ? "bg-rose-600"
                          : smartStatus.status === "completed"
                          ? "bg-emerald-600"
                          : "bg-[#007681]"
                      }`}
                      style={{ width: `${Math.min(100, Math.max(5, smartStatus.progress_pct))}%` }}
                    />
                  </div>
                </div>
              )}

              {smartStatus?.warnings && smartStatus.warnings.length > 0 && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 space-y-1">
                  {smartStatus.warnings.map((w, idx) => (
                    <div key={idx}>• {w}</div>
                  ))}
                </div>
              )}

              {/* مؤشرات ملخص سريعة */}
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3.5 text-center">
                  <div className="text-2xl font-bold text-[#007681] num">
                    {smartStatus?.cards?.length ?? catalogEntries.length}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">بطاقة جدول مفهرسة</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3.5 text-center">
                  <div className="text-2xl font-bold text-[#0A2342] num">
                    {smartStatus?.total_discovered || selectedOrg.physical_catalog.length}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">كائن مكتشف في القاعدة</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3.5 text-center">
                  <div className="text-2xl font-bold text-emerald-700 num">
                    {smartStatus?.retired_cleaned ?? 0}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">سجل قديم تم تنظيفه</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3.5 text-center">
                  <div className="text-sm font-bold text-[#0A2342] pt-1">
                    {smartStatus?.status === "completed" || selectedOrg.status === "active"
                      ? "جاهز لوكيل SQL"
                      : smartStatus?.status === "running"
                      ? "جارٍ الفهرسة..."
                      : "بانتظار التشغيل"}
                  </div>
                  <div className="mt-1 text-xs text-slate-600">
                    {smartStatus?.pgvector_enabled ? "PostgreSQL + pgvector" : "وضع الذاكرة"}
                  </div>
                </div>
              </div>
            </div>

            {/* جدول بطاقات الجداول المفهرسة + اختبار البحث الدلالي */}
            <div className="rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-[#0A2342]">
                    بطاقات الجداول النشطة المفهرسة لوكيل SQL
                  </h3>
                  <p className="text-xs text-slate-500">
                    كل بطاقة تجمع المعنى العربي، الأعمدة، علاقات الربط (JOIN)، والقيم المرجعية في متجه واحد سريع.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    value={cardFilter}
                    onChange={(e) => setCardFilter(e.target.value)}
                    placeholder="تصفية البطاقات (مثال: student أو طلاب)..."
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-[#0F172A] focus:border-[#007681] focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setViewMode("advanced")}
                    className="text-xs font-semibold text-[#007681] hover:underline whitespace-nowrap"
                  >
                    الوضع المتقدم (0–8) ←
                  </button>
                </div>
              </div>

              {(smartStatus?.cards?.length ?? 0) > 0 ? (
                <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3 max-h-80 overflow-y-auto pl-1">
                  {(smartStatus?.cards ?? [])
                    .filter((c) => {
                      const q = cardFilter.trim().toLowerCase();
                      if (!q) return true;
                      return (
                        c.technical_name.toLowerCase().includes(q) ||
                        c.label_ar.toLowerCase().includes(q)
                      );
                    })
                    .slice(0, 60)
                    .map((card) => (
                      <div
                        key={card.technical_name}
                        className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3 text-xs space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold text-[#0A2342] truncate">{card.label_ar}</span>
                          <span className="rounded bg-[#EFFBFC] px-1.5 py-0.5 text-[10px] font-semibold text-[#007681]">
                            {card.entry_type === "view" ? "مشهد" : "جدول"}
                          </span>
                        </div>
                        <div className="font-mono text-[11px] text-slate-600 truncate">
                          {card.technical_name}
                        </div>
                        <div className="flex flex-wrap gap-2 text-[11px] text-slate-500">
                          <span>{card.columns_count} عمود</span>
                          <span>• {card.relationships_count} علاقة JOIN</span>
                          {card.sample_values_count > 0 && (
                            <span>• {card.sample_values_count} قيمة مرجعية</span>
                          )}
                        </div>
                      </div>
                    ))}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-xs text-slate-600">
                  لا توجد بطاقات مفهرسة بعد. اضغط <strong>«تشغيل الفهرسة الذكية الآن»</strong> لبناء بطاقات الجداول النشطة خلال ثوانٍ.
                </div>
              )}

              {/* اختبار البحث الدلالي السريع */}
              {(selectedOrg.status === "active" || (smartStatus?.cards?.length ?? 0) > 0) && (
                <div className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/50 p-4">
                  <div className="text-xs font-bold text-emerald-900">
                    اختبار البحث الدلالي في بطاقات pgvector
                  </div>
                  <div className="flex gap-2">
                    <input
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="اختبر البحث بالعربية (مثال: الطلاب والتخصصات)"
                      className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-[#0F172A] focus:border-[#007681] focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const hits = await onboardingApi.semanticSearch(selectedOrg.id, searchQuery);
                          setSearchHits(hits);
                        } catch (err) {
                          setErrorMsg(err instanceof Error ? err.message : "فشل البحث الدلالي");
                        }
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#00636D]"
                    >
                      <Search className="h-3.5 w-3.5" />
                      <span>اختبار الفهرس</span>
                    </button>
                  </div>
                  {searchHits.map((hit) => (
                    <div key={hit.entry_id} className="flex items-center justify-between rounded-lg border border-emerald-200 bg-white px-3 py-2 text-xs">
                      <span>
                        <strong className="text-[#00636D]">{hit.label_ar}</strong> ({hit.schema_qualified_name})
                      </span>
                      <span className="num text-slate-600">تشابه: {hit.score.toFixed(3)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* قائمة المؤسسات وإنشاء ملف استلام جديد */}
          <div className="space-y-4 lg:col-span-4">
            <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
              <h2 className="mb-3 flex items-center gap-2 text-sm font-bold text-[#0A2342]">
                <Plus className="h-4 w-4 text-[#007681]" />
                <span>ملف المؤسسة</span>
              </h2>
              <div className="space-y-2.5 text-sm">
                <p className="text-xs leading-6 text-slate-600">إنشاء ملفات المؤسسات متاح لمدير المنصة فقط. استخدم الملف المرتبط بنطاق مؤسستك من القائمة.</p>
              </div>
            </div>

            <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
              <h3 className="mb-3 text-sm font-bold text-[#0A2342]">المؤسسات قيد التهيئة والنشطة ({orgs.length})</h3>
              <div className="space-y-2">
                {orgs.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void loadOrganization(item.id)}
                    className={`w-full rounded-xl border p-3 text-right transition ${
                      selectedOrg?.id === item.id
                        ? "border-[#007681] bg-[#EFFBFC] shadow-sm"
                        : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-slate-300 hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#0A2342]">{item.name}</span>
                      <span className={`rounded-full border px-2 py-0.5 text-[11px] ${statusBadge(item.status)}`}>
                        {item.status === "active" ? "مفعّلة" : "قيد الإعداد"}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-xs text-slate-600">
                      <span>{item.sector || "عام"}</span>
                      <span className="num">{item.progress}%</span>
                    </div>
                  </button>
                ))}
                {orgs.length === 0 && (
                  <p className="text-xs leading-6 text-slate-600">لا يوجد ملف تهيئة مرتبط بنطاق مؤسستك. اطلب من مدير المنصة تسجيل الملف وربطه بنطاق المؤسسة القائم.</p>
                )}
              </div>
            </div>
          </div>

          {/* مسار المراحل 0–8 التفصيلي */}
          <div className="space-y-4 lg:col-span-8">
            {!selectedOrg ? (
              <div className="flex h-64 items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white/80 text-sm text-slate-600">
                اختر ملف مؤسستك من القائمة لإدارة المصادر والمشاهد والمراحل 0–8.
              </div>
            ) : (
              <>
                {/* شريط المراحل 0–8 */}
                <div className="rounded-2xl border border-[#E2E8F0] bg-white p-3 shadow-sm">
                  <div className="grid grid-cols-3 gap-2 md:grid-cols-9">
                    {STAGES.map((st) => {
                      const Icon = st.icon;
                      const active = activeStage === st.key;
                      return (
                        <button
                          key={st.key}
                          type="button"
                          onClick={() => setActiveStage(st.key)}
                          className={`flex flex-col items-center gap-1 rounded-xl border p-2 text-center text-[11px] transition ${
                            active
                              ? "border-[#007681] bg-[#EFFBFC] text-[#004D54] shadow-sm"
                              : "border-[#E2E8F0] bg-[#F8FAFC] text-slate-700 hover:bg-slate-100 hover:text-[#0A2342]"
                          }`}
                        >
                          <Icon className="h-4 w-4" />
                          <span className="font-semibold">
                            {st.num}. {st.label}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* المرحلة 0 */}
                {activeStage === "intake" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex items-center justify-between">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلة 0: استلام الملف واعتماد الاكتمال</h3>
                      <span className={`rounded-full border px-3 py-1 text-xs ${statusBadge(selectedOrg.intake.approved ? "approved" : "pending")}`}>
                        {selectedOrg.intake.approved ? "معتمد" : "بانتظار الاعتماد"}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600">
                      الأهداف: {selectedOrg.intake.goals || "استبطان المخطط وتوليد الكتالوج الدلالي المعتمد."}
                    </p>
                    <button
                      type="button"
                      disabled={busy || selectedOrg.intake.approved}
                      onClick={() =>
                        void runAction("تم اعتماد المرحلة 0 (الاستلام).", () =>
                          onboardingApi.approveIntake(selectedOrg.id, operatorName)
                        )
                      }
                      className="rounded-lg bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-40"
                    >
                      اعتماد اكتمال الاستلام والانتقال للاتصال
                    </button>
                  </div>
                )}

                {/* المرحلة 1 */}
                {activeStage === "connection" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <h3 className="text-base font-bold text-[#0A2342]">المرحلة 1: مصادر البيانات الآمنة (قراءة فقط)</h3>
                    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3 text-xs">
                      <input
                        value={srcName}
                        onChange={(e) => setSrcName(e.target.value)}
                        placeholder="اسم المصدر"
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                      />
                      <select
                        value={srcEngine}
                        onChange={(e) => setSrcEngine(e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                      >
                        <option value="postgresql">PostgreSQL (عبر PR-1)</option>
                        <option value="sqlite">SQLite (قراءة فقط)</option>
                        <option value="mysql">MySQL</option>
                        <option value="mariadb">MariaDB</option>
                        <option value="sqlserver">SQL Server</option>
                      </select>
                      <input
                        value={srcDb}
                        onChange={(e) => setSrcDb(e.target.value)}
                        placeholder="اسم القاعدة / مسار SQLite"
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                      />
                      {srcEngine !== "sqlite" && (
                        <>
                          <input
                            value={srcHost}
                            onChange={(e) => setSrcHost(e.target.value)}
                            placeholder="المضيف (localhost)"
                            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                          />
                          <input
                            value={srcPort}
                            onChange={(e) => setSrcPort(e.target.value)}
                            placeholder="المنفذ (5433)"
                            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                          />
                          <input
                            value={srcUser}
                            onChange={(e) => setSrcUser(e.target.value)}
                            placeholder="مستخدم القراءة فقط"
                            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                          />
                        </>
                      )}
                      <input
                        value={srcSchema}
                        onChange={(e) => setSrcSchema(e.target.value)}
                        placeholder="المخطط (public)"
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                      />
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void runAction("تمت إضافة مصدر القراءة فقط.", () =>
                          onboardingApi.addSource(selectedOrg.id, {
                            name: srcName,
                            engine: srcEngine,
                            host: srcHost,
                            port: Number(srcPort) || 5432,
                            database: srcDb,
                            schema: srcSchema,
                            username: srcUser,
                            read_only: true,
                          })
                        )
                      }
                      className="rounded-lg bg-[#007681] px-4 py-2 text-xs font-bold text-white hover:bg-[#00636D]"
                    >
                      إضافة المصدر بصلاحية قراءة فقط
                    </button>

                    <div className="space-y-2 pt-2">
                      {selectedOrg.data_sources.map((src) => (
                        <div
                          key={src.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs"
                        >
                          <div>
                            <div className="font-semibold text-[#0A2342]">
                              {src.name} — <span className="text-[#00636D]">{src.engine}</span> ({src.database})
                            </div>
                            <div className="text-slate-600">
                              <Lock className="inline h-3 w-3 ml-1" />
                              قراءة فقط — تُستخدم كلمة المرور المشفّرة من الإعداد الأولي تلقائياً (اترك الحقل فارغاً إلا إذا أردت تجاوزها)
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            {src.engine !== "sqlite" && (
                              <input
                                type="password"
                                placeholder="اختياري (تُجلب من /setup)"
                                value={ephemeralPasswords[src.id] ?? ""}
                                onChange={(e) =>
                                  setEphemeralPasswords((prev) => ({ ...prev, [src.id]: e.target.value }))
                                }
                                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                              />
                            )}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void runAction("نجح اختبار الاتصال بالوضع الآمن.", async () => {
                                  const res = await onboardingApi.testSource(selectedOrg.id, src.id, {
                                    operator_name: operatorName,
                                    password: ephemeralPasswords[src.id] ?? "",
                                  });
                                  return res.organization;
                                })
                              }
                              className="rounded-lg bg-emerald-700 px-3 py-1.5 font-semibold text-white hover:bg-emerald-800"
                            >
                              اختبار الاتصال ({src.status})
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* المرحلة 2 */}
                {activeStage === "discovery" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h3 className="text-base font-bold text-[#0A2342]">المرحلة 2: الاكتشاف الحتمي للمخطط (Zero-LLM)</h3>
                        <p className="text-xs text-slate-600">
                          استخراج الكائنات، الأعمدة، المفاتيح، البصمة البنيوية SHA-256، والتوصيف العربي الحتمي من PR-1.
                        </p>
                      </div>
                      <label className="flex items-center gap-2 text-xs text-slate-700">
                        <input
                          type="checkbox"
                          checked={approveExternalAI}
                          onChange={(e) => setApproveExternalAI(e.target.checked)}
                        />
                        <span>موافقة صريحة لإثراء النطاقات عبر AI الرسمي</span>
                      </label>
                    </div>
                    <div className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                      <div className="font-bold text-[#0A2342]">اختر مصادر الاكتشاف</div>
                      <p className="mt-1 text-slate-600">
                        الاكتشاف يتصل بالمصادر المحددة فقط؛ المصادر غير المحددة تبقى كما هي.
                      </p>
                      <div className="mt-2 space-y-2">
                        {selectedOrg.data_sources.map((source) => (
                          <label key={source.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2">
                            <span className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                checked={discoverySourceIds.includes(source.id)}
                                onChange={(e) =>
                                  setDiscoverySourceIds((prev) =>
                                    e.target.checked
                                      ? [...prev, source.id]
                                      : prev.filter((sourceId) => sourceId !== source.id)
                                  )
                                }
                              />
                              <span className="font-semibold text-[#0A2342]">{source.name}</span>
                              <span className="text-slate-500" dir="ltr">{source.host}:{source.port}/{source.database}</span>
                            </span>
                            <span className={`rounded-full border px-2 py-0.5 ${statusBadge(source.status)}`}>
                              {source.status}
                            </span>
                          </label>
                        ))}
                      </div>
                      {selectedOrg.data_sources.length > 0 && discoverySourceIds.length === 0 && (
                        <p className="mt-2 text-rose-700">اختر مصدرًا واحدًا على الأقل قبل بدء الاكتشاف.</p>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={busy || selectedOrg.data_sources.length === 0 || discoverySourceIds.length === 0}
                      onClick={() =>
                        void runAction("اكتمل الاكتشاف الفيزيائي الحتمي.", () => {
                          const selectedPasswords = Object.fromEntries(
                            discoverySourceIds.map((sourceId) => [sourceId, ephemeralPasswords[sourceId] ?? ""])
                          );
                          return onboardingApi.startDiscovery(selectedOrg.id, {
                            operator_name: operatorName,
                            passwords: selectedPasswords,
                            source_ids: discoverySourceIds,
                            generate_ai_proposals: approveExternalAI,
                            approve_external_ai: approveExternalAI,
                          });
                        })
                      }
                      className="inline-flex items-center gap-2 rounded-lg bg-[#007681] px-4 py-2 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-40"
                    >
                      <Play className="h-3.5 w-3.5" />
                      <span>بدء الاستبطان الحتمي ({selectedOrg.physical_catalog.length} كائن مكتشف)</span>
                    </button>

                    <div className="max-h-72 space-y-2 overflow-y-auto pt-2">
                      {selectedOrg.physical_catalog.map((tbl) => (
                        <div key={tbl.object_ref} className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-[#00636D]">
                              {tbl.schema_qualified_name} — {tbl.label_ar}
                            </span>
                            <span className="rounded border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                              {tbl.object_type === "view" ? "مشهد SQL" : "جدول فيزيائي"} ({tbl.columns.length} عمود)
                            </span>
                          </div>
                          <p className="mt-1 text-slate-600">{tbl.description_ar}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* المرحلة 3 */}
                {activeStage === "domains" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلة 3: مراجعة واعتماد النطاقات الدلالية</h3>
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <label className="flex items-center gap-1.5 text-slate-700">
                          <input
                            type="checkbox"
                            checked={approveExternalAI}
                            onChange={(e) => setApproveExternalAI(e.target.checked)}
                          />
                          استخدام AI للاقتراحات
                        </label>
                        <button
                          type="button"
                          disabled={busy || selectedOrg.physical_catalog.length === 0}
                          onClick={() =>
                            void runAction("تم توليد اقتراحات النطاقات.", () =>
                              onboardingApi.analyzeDomains(selectedOrg.id, {
                                operator_name: operatorName,
                                use_ai: approveExternalAI,
                                approve_external_ai: approveExternalAI,
                              })
                            )
                          }
                          className="rounded-lg bg-[#007681] px-3 py-1.5 font-bold text-white hover:bg-[#00636D] disabled:opacity-40"
                        >
                          تحليل النطاقات
                        </button>
                        <button
                          type="button"
                          disabled={busy || selectedOrg.domains.length === 0}
                          onClick={() =>
                            void runAction("تم اعتماد جميع النطاقات الدلالية.", () =>
                              onboardingApi.bulkApproveStage(selectedOrg.id, "domains", operatorName)
                            )
                          }
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 font-bold text-white hover:bg-emerald-800 disabled:opacity-40"
                        >
                          اعتماد كل النطاقات
                        </button>
                      </div>
                    </div>
                    <div className="space-y-2.5">
                      {selectedOrg.domains.map((dom) => (
                        <div key={dom.id} className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 text-xs">
                          <div className="flex items-center justify-between">
                            <div className="font-bold text-[#0A2342]">
                              {dom.name_ar} <span className="text-slate-600">({dom.table_count} كائن)</span>
                            </div>
                            <div className="flex items-center gap-2">
                              <span className={`rounded-full border px-2 py-0.5 ${statusBadge(dom.status)}`}>
                                {dom.status}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  void runAction(`اعتماد النطاق ${dom.name_ar}`, () =>
                                    onboardingApi.reviewDomain(selectedOrg.id, dom.id, {
                                      decision: "approve",
                                      operator_name: operatorName,
                                    })
                                  )
                                }
                                className="rounded bg-emerald-700 px-2.5 py-1 text-white hover:bg-emerald-800"
                              >
                                اعتماد
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  void runAction(`تصعيد النطاق ${dom.name_ar}`, () =>
                                    onboardingApi.reviewDomain(selectedOrg.id, dom.id, {
                                      decision: "escalate",
                                      operator_name: operatorName,
                                      note: "يتطلب مراجعة مالك النطاق",
                                    })
                                  )
                                }
                                className="rounded bg-amber-700 px-2.5 py-1 text-white hover:bg-amber-800"
                              >
                                تصعيد
                              </button>
                            </div>
                          </div>
                          <p className="mt-1 text-slate-600">{dom.description}</p>
                        </div>
                      ))}
                    </div>

                    {/* نقل ودمج سريع */}
                    {selectedOrg.domains.length >= 2 && (
                      <div className="grid grid-cols-1 gap-3 border-t border-slate-200 pt-3 md:grid-cols-2 text-xs">
                        <div className="space-y-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                          <div className="font-semibold text-[#0A2342]">نقل كائن إلى نطاق آخر</div>
                          <select
                            value={moveTableRef}
                            onChange={(e) => setMoveTableRef(e.target.value)}
                            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                          >
                            <option value="">اختر كائناً...</option>
                            {selectedOrg.physical_catalog.map((t) => (
                              <option key={t.object_ref} value={t.object_ref}>
                                {t.schema_qualified_name}
                              </option>
                            ))}
                          </select>
                          <select
                            value={moveTargetDomainId}
                            onChange={(e) => setMoveTargetDomainId(e.target.value)}
                            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                          >
                            <option value="">اختر النطاق الهدف...</option>
                            {selectedOrg.domains.map((d) => (
                              <option key={d.id} value={d.id}>
                                {d.name_ar}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={!moveTableRef || !moveTargetDomainId}
                            onClick={() =>
                              void runAction("تم نقل الكائن إلى النطاق المحدد.", () =>
                                onboardingApi.moveTableToDomain(selectedOrg.id, {
                                  table_ref: moveTableRef,
                                  target_domain_id: moveTargetDomainId,
                                  operator_name: operatorName,
                                })
                              )
                            }
                            className="rounded bg-[#007681] px-3 py-1.5 font-semibold text-white hover:bg-[#00636D] disabled:opacity-40"
                          >
                            نقل الكائن
                          </button>
                        </div>
                        <div className="space-y-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                          <div className="font-semibold text-[#0A2342]">دمج نطاقين متشابهين</div>
                          <div className="flex flex-wrap gap-2">
                            {selectedOrg.domains.map((d) => (
                              <label key={d.id} className="flex items-center gap-1 text-slate-700">
                                <input
                                  type="checkbox"
                                  checked={mergeSelectedIds.includes(d.id)}
                                  onChange={(e) =>
                                    setMergeSelectedIds((prev) =>
                                      e.target.checked ? [...prev, d.id] : prev.filter((x) => x !== d.id)
                                    )
                                  }
                                />
                                <span>{d.name_ar}</span>
                              </label>
                            ))}
                          </div>
                          <input
                            value={mergeNameAr}
                            onChange={(e) => setMergeNameAr(e.target.value)}
                            placeholder="اسم النطاق المدمج"
                            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={mergeSelectedIds.length < 2 || mergeNameAr.trim().length < 2}
                            onClick={() =>
                              void runAction("تم دمج النطاقات بنجاح.", () =>
                                onboardingApi.mergeDomains(selectedOrg.id, {
                                  domain_ids: mergeSelectedIds,
                                  name_ar: mergeNameAr,
                                  description: "نطاق موحد بعد الدمج البشري.",
                                  operator_name: operatorName,
                                })
                              )
                            }
                            className="rounded bg-[#007681] px-3 py-1.5 font-semibold text-white hover:bg-[#00636D] disabled:opacity-40"
                          >
                            تنفيذ الدمج
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* المرحلة 4 */}
                {activeStage === "concepts" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلة 4: المفاهيم العربية والتصنيف الأمني</h3>
                      <div className="flex flex-wrap items-center gap-2">
                        <label className="flex items-center gap-1.5 text-xs text-slate-700">
                          <input
                            type="checkbox"
                            checked={approveExternalAI}
                            onChange={(e) => setApproveExternalAI(e.target.checked)}
                          />
                          استخدام AI للاقتراحات
                        </label>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction("تم تحديث المفاهيم مع حماية المعتمد منها.", () =>
                              onboardingApi.generateConcepts(selectedOrg.id, {
                                operator_name: operatorName,
                                regenerate: true,
                                use_ai: approveExternalAI,
                                approve_external_ai: approveExternalAI,
                              })
                            )
                          }
                          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                        >
                          إعادة توليد غير المعتمد
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction("تم اعتماد جميع المفاهيم.", () =>
                              onboardingApi.bulkApproveStage(selectedOrg.id, "concepts", operatorName)
                            )
                          }
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-800"
                        >
                          اعتماد الكل
                        </button>
                      </div>
                    </div>
                    <div className="max-h-80 space-y-2 overflow-y-auto">
                      {selectedOrg.concepts.slice(0, 60).map((con) => (
                        <div key={con.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                          <div>
                            <div className="font-semibold text-[#0A2342]">
                              {con.name_ar} — <span className="text-[#00636D]">{con.technical_name}</span>
                            </div>
                            <div className="text-slate-600">
                              النوع: {con.source_type} | التصنيف: {con.classification ?? "public"}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className={`rounded-full border px-2 py-0.5 ${statusBadge(con.status)}`}>
                              {con.status}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void runAction(`اعتماد المفهوم ${con.name_ar}`, () =>
                                  onboardingApi.reviewConcept(selectedOrg.id, con.id, {
                                    decision: "approve",
                                    operator_name: operatorName,
                                  })
                                )
                              }
                              className="rounded bg-emerald-700 px-2 py-1 text-white hover:bg-emerald-800"
                            >
                              اعتماد
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void runAction(`استبعاد المفهوم ${con.name_ar}`, () =>
                                  onboardingApi.reviewConcept(selectedOrg.id, con.id, {
                                    decision: "reject",
                                    operator_name: operatorName,
                                    note: "حجب عن الكتالوج المعتمد",
                                  })
                                )
                              }
                              className="rounded bg-rose-700 px-2 py-1 text-white hover:bg-rose-800"
                            >
                              حجب
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* المرحلة 5 */}
                {activeStage === "relationships" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلة 5: العلاقات الفيزيائية والدلالية</h3>
                      <div className="flex gap-2">
                        <label className="flex items-center gap-1.5 text-xs text-slate-700">
                          <input
                            type="checkbox"
                            checked={approveExternalAI}
                            onChange={(e) => setApproveExternalAI(e.target.checked)}
                          />
                          استخدام AI للاقتراحات
                        </label>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction("تم توليد مرشحي العلاقات.", async () => {
                              await onboardingApi.analyzeRelationships(selectedOrg.id, {
                                operator_name: operatorName,
                                use_ai: approveExternalAI,
                                approve_external_ai: approveExternalAI,
                              });
                            })
                          }
                          className="rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#00636D]"
                        >
                          تحليل مرشحي العلاقات
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction("تم اعتماد العلاقات المعلقة.", () =>
                              onboardingApi.bulkApproveStage(selectedOrg.id, "relationships", operatorName)
                            )
                          }
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-800"
                        >
                          اعتماد المعلّق
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 md:grid-cols-4 text-xs">
                      <select
                        value={relSourceCol}
                        onChange={(e) => setRelSourceCol(e.target.value)}
                        className="rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                      >
                        <option value="">عمود المصدر...</option>
                        {allColumns.map((c) => (
                          <option key={c.ref} value={c.ref}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                      <select
                        value={relTargetCol}
                        onChange={(e) => setRelTargetCol(e.target.value)}
                        className="rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                      >
                        <option value="">عمود الهدف...</option>
                        {allColumns.map((c) => (
                          <option key={c.ref} value={c.ref}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                      <input
                        value={relLabel}
                        onChange={(e) => setRelLabel(e.target.value)}
                        placeholder="وصف العلاقة اليدوية"
                        className="rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={!relSourceCol || !relTargetCol || relLabel.trim().length < 2}
                        onClick={() =>
                          void runAction("تمت إضافة العلاقة اليدوية.", async () => {
                            await onboardingApi.createManualRelationship(selectedOrg.id, {
                              source_column_refs: [relSourceCol],
                              target_column_refs: [relTargetCol],
                              cardinality: relCardinality,
                              label: relLabel,
                              rationale: "إضافة يدوية من شاشة المراجعة.",
                              operator_name: operatorName,
                            });
                            setRelLabel("");
                          })
                        }
                        className="rounded bg-[#007681] px-3 py-1.5 font-semibold text-white hover:bg-[#00636D] disabled:opacity-40"
                      >
                        إضافة علاقة يدوية
                      </button>
                    </div>

                    <div className="space-y-2">
                      {selectedOrg.relationships.map((rel) => (
                        <div key={rel.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                          <div>
                            <div className="font-bold text-[#0A2342]">{rel.label}</div>
                            <div className="text-slate-600">
                              {rel.source_table}.{rel.source_column} → {rel.target_table}.{rel.target_column} |{" "}
                              <span className="font-medium text-[#00636D]">
                                {rel.origin === "declared" ? "مفتاح أجنبي معلن" : rel.origin === "manual" ? "يدوي" : "مقترح بالذكاء"}
                              </span>
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className={`rounded-full border px-2 py-0.5 ${statusBadge(rel.status)}`}>{rel.status}</span>
                            <button
                              type="button"
                              onClick={() =>
                                void runAction("اعتماد العلاقة.", async () => {
                                  await onboardingApi.reviewRelationship(selectedOrg.id, rel.id, {
                                    decision: "approve",
                                    operator_name: operatorName,
                                  });
                                })
                              }
                              className="rounded bg-emerald-700 px-2 py-1 text-white hover:bg-emerald-800"
                            >
                              اعتماد
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void runAction("رفض العلاقة.", async () => {
                                  await onboardingApi.reviewRelationship(selectedOrg.id, rel.id, {
                                    decision: "reject",
                                    operator_name: operatorName,
                                  });
                                })
                              }
                              className="rounded bg-rose-700 px-2 py-1 text-white hover:bg-rose-800"
                            >
                              رفض
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* المرحلة 6 */}
                {activeStage === "activation" && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="flex items-center justify-between">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلة 6: بوابة التفعيل والربط بـ pgvector و Catalog v2</h3>
                      <span className={`rounded-full border px-3 py-1 text-xs ${statusBadge(selectedOrg.status)}`}>
                        {selectedOrg.status === "active" ? "مفعّلة ومفهرسة" : readiness?.ready ? "جاهزة للتفعيل" : "محجوبة بالمعوقات"}
                      </span>
                    </div>

                    {readiness && readiness.blockers.length > 0 && (
                      <div className="space-y-1.5 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-medium text-amber-900">
                        {readiness.blockers.map((b) => (
                          <div key={b.code}>• المرحلة {b.stage}: {b.message}</div>
                        ))}
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2 text-xs">
                      <input
                        value={handoverNote}
                        onChange={(e) => setHandoverNote(e.target.value)}
                        className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={busy || selectedOrg.status === "active" || !readiness?.ready}
                        onClick={() =>
                          void runAction("تم تفعيل المؤسسة وفهرسة المعرفة المعتمدة في pgvector.", () =>
                            onboardingApi.activateOrganization(selectedOrg.id, {
                              operator_name: operatorName,
                              handover_note: handoverNote,
                            })
                          )
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 font-bold text-white hover:bg-emerald-800 disabled:opacity-40"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        <span>اعتماد التسليم وتفعيل Catalog v2</span>
                      </button>
                    </div>

                    {selectedOrg.status === "active" && (
                      <div className="space-y-4 border-t border-slate-200 pt-4">
                        <div>
                          <h4 className="mb-2 text-xs font-bold text-[#00636D]">
                            مشاهد Catalog v2 المعتمدة الجاهزة لوكيل SQL ({catalogEntries.length})
                          </h4>
                          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                            {catalogEntries.map((entry) => (
                              <div key={entry.view} className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                                <div className="font-bold text-[#0A2342]">{entry.view}</div>
                                <div className="mt-1 text-slate-600">{entry.description}</div>
                                <div className="mt-1.5 text-[11px] font-medium text-emerald-700">
                                  الأعمدة ({entry.columns.length}) | المصدر: {entry.source}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>

                        <div className="space-y-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                          <div className="flex gap-2">
                            <input
                              value={searchQuery}
                              onChange={(e) => setSearchQuery(e.target.value)}
                              placeholder="ابحث دلالياً بالعربية (مثال: الطلاب والرسوم)"
                              className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                            />
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  const hits = await onboardingApi.semanticSearch(selectedOrg.id, searchQuery);
                                  setSearchHits(hits);
                                } catch (err) {
                                  setErrorMsg(err instanceof Error ? err.message : "فشل البحث الدلالي");
                                }
                              }}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#00636D]"
                            >
                              <Search className="h-3.5 w-3.5" />
                              <span>بحث دلالي</span>
                            </button>
                          </div>
                          {searchHits.map((hit) => (
                            <div key={hit.entry_id} className="flex items-center justify-between rounded-lg border border-[#E2E8F0] bg-white px-3 py-2 text-xs">
                              <span>
                                <strong className="text-[#00636D]">{hit.label_ar}</strong> ({hit.schema_qualified_name})
                              </span>
                              <span className="num text-slate-600">تشابه: {hit.score.toFixed(3)}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* المرحلتان 7 و 8 */}
                {(activeStage === "monitoring" || activeStage === "schema") && (
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-5 space-y-4 shadow-sm">
                    <div className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                      <div className="font-bold text-[#0A2342]">اختر مصادر فحص المخطط</div>
                      <p className="mt-1 text-slate-600">سيُفحص المحدد فقط؛ ترك مصدر قديم دون تحديد لا يوقف الفحص ولا يغيّر سجله.</p>
                      <div className="mt-2 space-y-2">
                        {selectedOrg.data_sources.map((source) => (
                          <label key={source.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
                            <span className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                checked={monitorSourceIds.includes(source.id)}
                                onChange={(e) => setMonitorSourceIds((prev) =>
                                  e.target.checked ? [...prev, source.id] : prev.filter((id) => id !== source.id)
                                )}
                              />
                              <span className="font-semibold text-[#0A2342]">{source.name}</span>
                              <span className="text-slate-500" dir="ltr">{source.host}:{source.port}/{source.database}</span>
                            </span>
                            <span className={`rounded-full border px-2 py-0.5 ${statusBadge(source.status)}`}>{source.status}</span>
                          </label>
                        ))}
                      </div>
                      {monitorSourceIds.length === 0 && <p className="mt-2 text-rose-700">اختر مصدرًا واحدًا على الأقل.</p>}
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-base font-bold text-[#0A2342]">المرحلتان 7 و 8: مراقبة المخطط والمزامنة التزايدية</h3>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busy || selectedOrg.status !== "active" || monitorSourceIds.length === 0}
                          onClick={() =>
                            void runAction("تم فحص صحة المخطط مقابل خط الأساس.", () =>
                              onboardingApi.monitorSchema(selectedOrg.id, {
                                operator_name: operatorName,
                                passwords: ephemeralPasswords,
                                source_ids: monitorSourceIds,
                              })
                            )
                          }
                          className="rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-40"
                        >
                          فحص المخطط الآن
                        </button>
                        <button
                          type="button"
                          disabled={busy || selectedOrg.status !== "active"}
                          onClick={() =>
                            void runAction("تمت مزامنة التغييرات المعتمدة مع pgvector.", () =>
                              onboardingApi.syncSemanticCatalog(selectedOrg.id, operatorName)
                            )
                          }
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-40"
                        >
                          مزامنة الفهرس والكتالوج
                        </button>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {selectedOrg.schema_changes.map((chg) => (
                        <div key={chg.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs">
                          <div>
                            <div className="font-bold text-[#0A2342]">{chg.title}</div>
                            <div className="text-slate-600">{chg.details}</div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className={`rounded-full border px-2 py-0.5 ${statusBadge(chg.status)}`}>{chg.status}</span>
                            {chg.status === "pending" && (
                              <>
                                <button
                                  type="button"
                                  onClick={() =>
                                    void runAction("اعتماد تغيير المخطط.", () =>
                                      onboardingApi.decideSchemaChange(selectedOrg.id, chg.id, {
                                        decision: "approve",
                                        operator_name: operatorName,
                                      })
                                    )
                                  }
                                  className="rounded bg-emerald-700 px-2.5 py-1 text-white hover:bg-emerald-800"
                                >
                                  اعتماد للمزامنة
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    void runAction("رفض التغيير.", () =>
                                      onboardingApi.decideSchemaChange(selectedOrg.id, chg.id, {
                                        decision: "reject",
                                        operator_name: operatorName,
                                      })
                                    )
                                  }
                                  className="rounded bg-rose-700 px-2.5 py-1 text-white hover:bg-rose-800"
                                >
                                  تجاهل
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      ))}
                      {selectedOrg.schema_changes.length === 0 && (
                        <p className="text-xs text-slate-600">لا توجد تغييرات معلّقة في المخطط. الحالة مستقرة.</p>
                      )}
                    </div>
                  </div>
                )}

                {/* التحكم في إعادة تعيين المراحل وسجل التدقيق */}
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 text-xs space-y-2.5 shadow-sm">
                    <div className="flex items-center gap-1.5 font-bold text-amber-800">
                      <RotateCcw className="h-4 w-4" />
                      <span>إعادة تعيين مرحلة وتبعياتها بأمان</span>
                    </div>
                    <div className="flex gap-2">
                      <select
                        value={resetTarget}
                        onChange={(e) => setResetTarget(e.target.value)}
                        className="rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] focus:border-[#007681] focus:outline-none"
                      >
                        {STAGES.map((s) => (
                          <option key={s.key} value={s.key}>
                            {s.num}. {s.label}
                          </option>
                        ))}
                      </select>
                      <input
                        value={resetReason}
                        onChange={(e) => setResetReason(e.target.value)}
                        placeholder="سبب إعادة التعيين"
                        className="flex-1 rounded border border-slate-300 bg-white px-2 py-1.5 text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void runAction(`تمت إعادة تعيين المرحلة (${resetTarget}) والمراحل التابعة لها.`, () =>
                            onboardingApi.resetStage(selectedOrg.id, resetTarget, {
                              operator_name: operatorName,
                              reason: resetReason,
                              confirm: true,
                            })
                          )
                        }
                        className="rounded bg-amber-700 px-3 py-1.5 font-bold text-white hover:bg-amber-800"
                      >
                        تصفير
                      </button>
                    </div>
                  </div>

                  <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 text-xs shadow-sm">
                    <div className="mb-2 font-bold text-[#0A2342]">آخر إجراءات التدقيق البشري</div>
                    <div className="max-h-28 space-y-1.5 overflow-y-auto text-slate-700">
                      {selectedOrg.audit_logs.slice(0, 6).map((log) => (
                        <div key={log.id} className="flex justify-between border-b border-slate-200 pb-1">
                          <span>
                            <strong className="text-[#00636D]">{log.actor}</strong>: {log.details}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
        )}
      </div>
    </AppShell>
  );
}
