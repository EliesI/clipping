import { describe, expect, it } from "vitest";
import { activePost, commercialLabel, consentKey, type Creator, emptyForm, payload, problems, suggestCaption,
  toLocalInput, type Post } from "./tiktok";

const creator: Creator = {
  nickname: "Sly", username: "sly", display_name: "Sly", avatar: null, privacy_options: ["MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
  comment_disabled: false, duet_disabled: true, stitch_disabled: false, max_duration_s: 600,
};
const NOW = new Date("2026-10-13T12:00:00").getTime();

describe("légende proposée", () => {
  it("description puis hashtags absents, sinon le titre", () => {
    expect(suggestCaption({ title: "T", description: "Il craque #fyp", hashtags: ["fyp", "#gaming"] }, "x"))
      .toBe("Il craque #fyp #gaming");
    expect(suggestCaption({ title: "Titre", description: "", hashtags: [] }, "x")).toBe("Titre");
    expect(suggestCaption(undefined, "Le moment")).toBe("Le moment");
  });
});

describe("règles de l'écran de publication", () => {
  it("publication directe : confidentialité choisie, sans valeur par défaut", () => {
    const f = emptyForm("x");
    expect(f.privacy).toBeNull();
    expect(problems(f, creator, 20, true, NOW)).toEqual(["privacy"]);
    expect(problems({ ...f, privacy: "PUBLIC_TO_EVERYONE" }, creator, 20, true, NOW)).toEqual(["privacy"]);
    expect(problems({ ...f, privacy: "SELF_ONLY" }, creator, 20, true, NOW)).toEqual([]);
    expect(problems(f, creator, 20, false, NOW)).toEqual([]);          // brouillon : réglages faits dans TikTok
  });
  it("contenu commercial : un choix exigé, contenu de marque jamais privé", () => {
    const f = { ...emptyForm("x"), privacy: "SELF_ONLY" as const, commercial: true };
    expect(problems(f, creator, 20, true, NOW)).toEqual(["brandChoice"]);
    expect(problems({ ...f, brandContent: true }, creator, 20, true, NOW)).toEqual(["brandedPrivate"]);
    expect(problems({ ...f, brandOrganic: true }, creator, 20, true, NOW)).toEqual([]);
    expect(commercialLabel({ ...f, brandOrganic: true })).toBe("labelPromotional");
    expect(commercialLabel({ ...f, brandOrganic: true, brandContent: true })).toBe("labelPaid");
    expect(consentKey({ ...f, brandContent: true })).toBe("consentBranded");
    expect(consentKey(f)).toBe("consentMusic");
  });
  it("durée maximale du compte, légende et date de programmation", () => {
    const f = { ...emptyForm("x"), privacy: "SELF_ONLY" as const };
    expect(problems(f, creator, 700, true, NOW)).toEqual(["duration"]);
    expect(problems({ ...f, caption: "a".repeat(2201) }, creator, 20, true, NOW)).toEqual(["caption"]);
    const later = { ...f, when: "later" as const };
    expect(problems({ ...later, at: "" }, creator, 20, true, NOW)).toEqual(["schedule"]);
    expect(problems({ ...later, at: toLocalInput(new Date(NOW + 60_000)) }, creator, 20, true, NOW)).toEqual(["schedule"]);
    expect(problems({ ...later, at: toLocalInput(new Date(NOW + 3600_000)) }, creator, 20, true, NOW)).toEqual([]);
  });
  it("corps envoyé : brouillon sans réglages, date en UTC", () => {
    const f = { ...emptyForm("x"), privacy: "SELF_ONLY" as const, allowComment: true, commercial: true, brandOrganic: true };
    expect(payload(f, false)).toMatchObject({ mode: "draft", privacy: null, allow_comment: false, brand_organic: false });
    expect(payload(f, true)).toMatchObject({ mode: "direct", privacy: "SELF_ONLY", allow_comment: true, brand_organic: true,
      scheduled_at: null });
    const at = new Date(NOW + 3600_000);
    expect(payload({ ...f, when: "later", at: toLocalInput(at) }, true).scheduled_at).toBe(at.toISOString());
  });
});

it("publication active : la première en cours ou programmée", () => {
  const p = (id: number, state: Post["state"]) => ({ id, state }) as Post;
  expect(activePost([p(1, "published"), p(2, "scheduled")])?.id).toBe(2);
  expect(activePost([p(1, "failed")])).toBeNull();
});
