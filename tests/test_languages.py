#!/usr/bin/env python3
"""Language detection, the phrase packs and reading text in other languages."""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import languages  # noqa: E402
from voice_companion import render  # noqa: E402

# Languages other than English are out of scope until the plan of record is done: the owner's word of 2026-11-28. These tests come back with
# them. Known by then: the rule of the same day that code read as words brings no pause
# changed a few readings here (a space, or nothing, where a pause stood next to a code
# span), so update those expectations first. The skip is on each class that reads a text in
# another language: raised at import, it would stop every other module loaded by name in the
# same run. Detection runs, since it decides whether a text is read as English at all.
LATER = unittest.skip("other languages are out of scope until the plan of record is done")


def plain(text):
    return re.sub(r"\s+", " ", re.sub(r"\[\[slnc \d+\]\]", " ", text)).strip()


class DetectTest(unittest.TestCase):
    def test_writing_systems(self):
        cases = {
            "修正は `src/auth/session.py` にあります。テストはすべて成功しました。": "ja",
            "修复在这个文件中。所有测试都通过了，请确认。": "zh",
            "修復在這個檔案裡。所有測試都通過了，請確認。": "zh-Hant",
            "수정 사항은 세션 파일에 있습니다. 모든 테스트가 통과했습니다.": "ko",
            "Исправление находится в файле сессии. Все тесты прошли.": "ru",
        }
        for text, expected in cases.items():
            self.assertEqual(languages.detect(text), expected, text)

    def test_latin_languages_by_function_words(self):
        cases = {
            "El error está en la función de inicio y no se puede reproducir con los datos de prueba.": "es",
            "Le correctif est dans le fichier de session et les tests sont au vert pour cette version.": "fr",
            "Der Fehler ist im Sitzungsmodul und wird mit dem nächsten Commit nicht mehr auftreten.": "de",
            "O erro está na função de início e não se pode reproduzir com os dados de teste.": "pt",
            "The fix is in the session file. It compares the cookie name, not its expiry.": "en",
        }
        for text, expected in cases.items():
            self.assertEqual(languages.detect(text), expected, text)

    def test_code_and_links_do_not_decide(self):
        self.assertEqual(languages.detect("Run `npm install` and open `http://localhost:3000`."), "en")
        self.assertEqual(languages.detect("`git status` を実行してください。"), "ja")
        self.assertEqual(languages.detect("```python\nprint('こんにちは')\n```\nThat prints a greeting."), "en")

    def test_too_little_text_is_english(self):
        for text in ("OK.", "", "`x`", "No."):
            self.assertEqual(languages.detect(text), "en", text)

    def test_two_function_words_of_a_language_and_none_of_english_decide_a_short_text(self):
        cases = {
            "Edita el archivo `config.json` y ejecuta `npm test`.": "es",
            "Los cambios están en la rama.": "es",
            "Ejecuta `make test` y abre `config.json` antes de subir.": "es",
            "Esto es de la casa.": "es",
            "Le test est vert.": "fr",
            "Das ist neu.": "de",
            "Os testes passaram com sucesso.": "pt",
            # A letter of French (è) does not take the sentence from the language whose words it holds.
            "Questo è nuovo.": "it",
        }
        for text, expected in cases.items():
            self.assertEqual(languages.detect(text), expected, text)

    def test_a_letter_one_word_or_a_word_of_english_leaves_a_short_text_english(self):
        for text in ("Müller's fix merged.", "Rename x to y.", "Los Angeles timezone fixed.", "Plot x vs y.",
                     "Tests pass.", "Fix el bug.", "De test is groen."):
            self.assertEqual(languages.detect(text), "en", text)

    def test_too_short_to_tell_borrows_the_language_the_caller_remembers(self):
        # "Listo." holds no function word of any language: without a fallback it is
        # English, and with one it is the language the conversation was last in.
        for text in ("Listo.", "Hecho.", "3.5", "OK"):
            self.assertEqual(languages.detect(text), "en", text)
            self.assertEqual(languages.detect(text, "es"), "es", text)
        # Evidence still wins over the fallback.
        self.assertEqual(languages.detect("Las pruebas pasan y el resto no.", "ja"), "es")

    def test_a_word_said_twice_is_one_word(self):
        # English words that are function words elsewhere: y, come, do, die, con.
        for text in ("Set y = x + y", "Come, come.", "Do push, do merge.", "Processes die, die again.",
                     "Con man, con job."):
            self.assertEqual(languages.detect(text), "en", text)

    def test_only_a_whole_word_counts(self):
        # The letters of y_i, or of ce inside a digest, are no word of Spanish or French.
        for text in ("$$\\sum_{i=1}^{n} (y_i - \\hat{y}_i)^2$$",
                     "6a9e62dad033790aef722dbd370e0ce76ce17b73627ba3ae679f537049350b39"):
            self.assertEqual(languages.detect(text), "en", text)

    def test_packs(self):
        self.assertEqual(languages.pack("ja")["this"], "こちら")
        self.assertEqual(languages.pack("zh-Hant")["these"], "這些")
        self.assertEqual(languages.pack("ja")["about"], "約")
        self.assertEqual(languages.pack("zh")["about"], "约")
        self.assertEqual(languages.pack("zh-Hant")["about"], "約")
        self.assertEqual(languages.pack("es")["about"], "aproximadamente")
        self.assertEqual(languages.pack("en")["about"], "")
        self.assertEqual(languages.pack("zh")["range"], "到")
        self.assertEqual(languages.pack("zh-Hant")["range"], "到")
        # The Japanese pack's word table is empty: plain literals are read as they stand
        # (the owner, 2026-12-12), so no katakana list is needed.
        self.assertEqual(languages.pack("ja")["words"], {})
        # A language without a pack says nothing of its own.
        self.assertEqual(languages.pack("sw")["code"], "")
        self.assertEqual((languages.pack("sw")["this"], languages.pack("sw")["these"]), ("", ""))
        self.assertIn("es", languages.supported())

    def test_every_pack_has_a_word_for_this_and_for_these_and_names_no_kind(self):
        words = {
            "ja": ("こちら", "こちら"), "zh": ("这个", "这些"), "zh-Hant": ("這個", "這些"), "ko": ("이것", "이것들"),
            "es": ("esto", "estos"), "fr": ("ceci", "ceux-ci"), "de": ("dies", "diese"), "pt": ("isto", "estes"),
            "it": ("questo", "questi"),
        }
        self.assertEqual(sorted(words), languages.supported())
        for language, (this, these) in words.items():
            pack = languages.pack(language)
            self.assertEqual((pack["this"], pack["these"]), (this, these), language)
            for kind in ("link", "file", "folder", "snippet"):
                self.assertNotIn(kind, pack, (language, kind))


@LATER
class OtherLanguageRenderTest(unittest.TestCase):
    def test_japanese(self):
        source = (
            "修正は `src/auth/session.py` にあります。テストは**すべて**成功しました。\n\n"
            "- 原因: `expires_at` を無視していました\n\n"
            "```bash\nmake test\n```\n\n詳細は https://example.com/docs を見てください。"
        )
        out = render.render(source, "ja")
        self.assertEqual(
            plain(out),
            "修正は こちら にあります。 テストはすべて成功しました。 原因： expires at を無視していました。 "
            "make test。 詳細は こちら を見てください。",
        )
        self.assertIn("にあります。 [[slnc 200]] テストは", out)
        self.assertIn("修正は こちら [[slnc 300]] にあります", out)  # a short pause after "this"
        self.assertNotIn("the ", plain(out))

    def test_chinese_table_and_repeated_noun(self):
        source = (
            "修复在 `src/auth/session.py` 文件中。\n\n"
            "| 检查 | 结果 |\n|---|---|\n| 单元测试 | 通过 |\n| 代码检查 | 通过 |\n\n运行 `make test` 确认。"
        )
        self.assertEqual(
            plain(render.render(source, "zh")),
            "修复在 这个 文件中。 运行 make test 确认。",
        )

    def test_spanish(self):
        source = "El error está en `src/auth/session.py`. Mira `docs/` y `--force`.\n\n```python\nprint('hola')\n```"
        self.assertEqual(
            plain(render.render(source, "es")),
            "El error está en esto. Mira esto y esto.",
        )

    def test_an_aside_in_brackets_is_left_out_in_other_languages_too(self):
        quake = "震源地: 熊本県天草・芦北地方(北緯３２．３度　東経１３０．４度　深さ　１０ｋｍ)"
        self.assertEqual(render.render(quake, "ja"), "震源地：熊本県天草、芦北地方。")
        # Either width of bracket, also mixed.
        self.assertEqual(render.render("この設定（任意)は後で変えられます。", "ja"), "この設定は後で変えられます。")
        self.assertEqual(render.render("点击保存（可选）。", "zh"), "点击保存。")
        self.assertEqual(plain(render.render("Guarda el archivo (opcional) ahora.", "es")), "Guarda el archivo ahora.")

    def test_an_aside_that_warns_is_never_left_out(self):
        self.assertEqual(render.render("実行してください（元に戻せません）。", "ja"), "実行してください、元に戻せません。")
        self.assertEqual(render.render("删除文件（不可恢复）。", "zh"), "删除文件，不可恢复。")
        self.assertEqual(plain(render.render("Borra la carpeta (no se puede deshacer).", "es")),
                         "Borra la carpeta, no se puede deshacer.")
        self.assertEqual(plain(render.render("Lösche den Ordner (nur mit Sicherung).", "de")),
                         "Lösche den Ordner, nur mit Sicherung.")

    def test_without_the_words_of_a_warning_every_aside_is_read(self):
        # Russian has no pack: what a warning looks like there is not known.
        out = render.render("Запустите команду (не на Windows) сейчас.", "ru")
        self.assertIn("не на Windows", out)

    def test_a_selection_that_is_all_aside_is_still_read(self):
        self.assertIn("北緯３２.３度", render.render("(北緯３２．３度　東経１３０．４度)", "ja"))
        self.assertEqual(render.render("(just this aside)"), "just this aside.")

    def test_a_space_in_japanese_or_chinese_is_a_short_break(self):
        # The voices run straight over a space; a comma makes the break.
        self.assertEqual(render.render("北緯３２．３度　東経１３０．４度　深さ　１０ｋｍ", "ja"),
                         "北緯３２.３度、東経１３０.４度、深さ、１０ｋｍ。")
        self.assertEqual(render.render("東京 大阪 名古屋に行きます。", "ja"), "東京、大阪、名古屋に行きます。")
        self.assertEqual(render.render("北京 上海 广州。", "zh"), "北京，上海，广州。")
        # Next to Latin letters or figures a space is ordinary spacing.
        self.assertEqual(render.render("Claude Code の設定は 10 個あります。", "ja"), "Claude Code の設定は 10 個あります。")
        # At the edge of a line, or beside a mark that already pauses, it is layout.
        self.assertEqual(plain(render.render("　　终わりです。　次に進みます。　", "ja")), "终わりです。 次に進みます。")
        self.assertNotIn("、", render.render("终わりです。　次に進みます。", "ja"))
        # Korean writes spaces between words: they stay what they are.
        self.assertEqual(render.render("담당자는 김 민수입니다.", "ko"), "담당자는 김 민수입니다.")

    def test_a_pause_comes_after_a_wide_comma_and_never_before_a_wide_stop(self):
        # As with an ASCII comma, the pause that follows a literal moves behind the comma, and a stop has one of its own.
        for text, language in (("手順は `make test`、`npm install`。次に進みます。", "ja"),
                               ("运行 `make test`，然后 `npm install`。接下来继续。", "zh"),
                               ("手順は `make test`！`npm install`？終わり。", "ja")):
            out = render.render(text, language)
            self.assertNotRegex(out, r"\[\[slnc \d+\]\]\s*[、。，！？]", (text, out))
        self.assertIn("make test、", render.render("手順は `make test`、実行します。", "ja"))
        self.assertIn("make test，", render.render("运行 `make test`，然后继续。", "zh"))

    def test_a_full_stop_does_not_end_a_japanese_or_chinese_sentence(self):
        # There it is a decimal point, a list number or part of a name.
        out = render.render("手順 1. を実行して、Ver. 2 を使います。次に進みます。", "ja")
        self.assertEqual(out, "手順 1. を実行して、Ver. 2 を使います。 [[slnc 200]] 次に進みます。")
        self.assertEqual(languages.narrow_ends("ja"), "!?")
        self.assertEqual(languages.narrow_ends("zh-Hant"), "!?")
        self.assertEqual(languages.narrow_ends("ko"), ".!?")
        self.assertEqual(languages.narrow_ends("en"), ".!?")
        # English is unchanged.
        self.assertEqual(render.render("Use Ver. 2 now. Then go on."), "Use Ver. [[slnc 200]] 2 now. [[slnc 200]] Then go on.")

    def test_language_without_a_pack_leaves_pauses(self):
        out = render.render("Tämä on koodi:\n\n```sh\nls\n```\n\nValmis `x = 1`.", "fi")
        self.assertEqual(plain(out), "Tämä on koodi, ls. Valmis.")

    def test_english_is_unchanged_by_default(self):
        self.assertEqual(render.render("Run `make test` now."), render.render("Run `make test` now.", "en"))


@LATER
class JapaneseRulesTest(unittest.TestCase):
    """Japanese as read from agent replies and from web pages (news, shops, mail)."""

    def test_dates_are_said_as_dates(self):
        # Heard as "...1902..." before: the aside went and the two figures ran together.
        self.assertEqual(render.render("2026/11/19(木)02:22", "ja"), "2026年11月19日木曜日、02:22。")
        self.assertEqual(render.render("11/25(火) 14:00から", "ja"), "11月25日火曜日、14:00から。")
        self.assertEqual(render.render("2026/11/22", "ja"), "2026年11月22日。")
        self.assertEqual(render.render("11/25(火) 10:00〜11:00", "ja"), "11月25日火曜日、10:00から11:00。")
        # Without a year or a weekday a slash may be a fraction, a score or a date: a break.
        self.assertEqual(render.render("9/10", "ja"), "9、10。")
        self.assertEqual(render.render("送信/受信", "ja"), "送信、受信。")

    def test_a_weekday_or_holiday_after_a_date_is_content(self):
        self.assertEqual(render.render("11月23日（月・祝）に開催", "ja"), "11月23日月曜日、祝日に開催。")
        self.assertEqual(render.render("5月3日(祝)は休みです。", "ja"), "5月3日祝日は休みです。")
        # After anything else the same bracket is an aside.
        self.assertEqual(render.render("ラーメン（木）はおいしい。", "ja"), "ラーメンはおいしい。")

    def test_short_forms_are_content(self):
        self.assertEqual(render.render("株式会社サンプル（㈱サンプル）", "ja"), "株式会社サンプル。")
        self.assertEqual(render.render("サンプル(株)の製品", "ja"), "サンプル株式会社の製品。")
        self.assertEqual(render.render("(有)山田商店", "ja"), "有限会社山田商店。")
        self.assertEqual(render.render("3,980円（税込）です。", "ja"), "3,980円税込です。")
        self.assertEqual(render.render("震度5(暫定)3回", "ja"), "震度5暫定、3回。")

    def test_a_count_after_a_number_is_content(self):
        self.assertEqual(render.render("★★★★☆ 4.2（１２３件）", "ja"), "4.2、１２３件。")

    def test_a_dropped_aside_never_joins_two_figures(self):
        self.assertEqual(render.render("12(約)34", "ja"), "12、34。")
        self.assertEqual(render.render("この設定（任意）は後で変えられます。", "ja"), "この設定は後で変えられます。")

    def test_a_reading_in_brackets_is_said_once(self):
        self.assertEqual(render.render("東京（とうきょう）と大阪（おおさか）", "ja"), "東京と大阪。")

    def test_colon_and_comma_with_a_space_are_pauses(self):
        self.assertEqual(render.render("最大震度: 震度5弱", "ja"), "最大震度：震度5弱。")
        self.assertEqual(render.render("東京, 大阪; 名古屋", "ja"), "東京、大阪、名古屋。")
        # A time and a ratio keep their marks. A colon and a space between Latin words is a comma, as in
        # English: a voice may say its name.
        self.assertEqual(render.render("02:22 に 16:9 で key: value を表示", "ja"),
                         "02:22 に 16:9 で key, value を表示。")

    def test_pictographs_are_not_named(self):
        self.assertEqual(render.render("✅ テスト成功 🎉", "ja"), "テスト成功。")
        self.assertEqual(render.render("⚠️ 本番に書き込みます", "ja"), "注意、本番に書き込みます。")
        self.assertEqual(render.render("5✅3", "ja"), "5、3。")
        # The same holds on the English path; a warning sign says "Warning".
        self.assertEqual(render.render("Done ✅ tests pass 🎉"), "Done tests pass.")
        self.assertEqual(render.render("⚠️ Careful: this deletes files."), "Warning, Careful, this deletes files.")

    def test_decorative_marks_are_not_named(self):
        self.assertEqual(render.render("■ 概要\n● 原因\n◆ 対策\n▼ 詳細", "ja"), "概要。 原因。 対策。 詳細。")
        self.assertEqual(render.render("在庫：残り３点 ※在庫は変動します", "ja"), "在庫：残り３点、在庫は変動します。")
        self.assertEqual(render.render("・ テストを追加", "ja"), "テストを追加。")

    def test_a_line_of_symbols_is_left_out(self):
        out = render.render("本文です。\n────────\n＝＝＝＝\n本文の続きです。", "ja")
        self.assertEqual(plain(out), "本文です。 本文の続きです。")

    def test_ranges_are_said_as_ranges(self):
        self.assertEqual(render.render("3〜5人で作業します。", "ja"), "3から5人で作業します。")
        self.assertEqual(render.render("東京〜大阪は新幹線です。", "ja"), "東京から大阪は新幹線です。")
        self.assertEqual(render.render("10:00〜11:00", "ja"), "10:00から11:00。")
        # Between two times a hyphen is a range, whichever is the later.
        self.assertEqual(render.render("17:30-9:00", "ja"), "17:30から9:00。")

    def test_a_hyphen_inside_a_number_or_a_word_is_left_to_the_voice(self):
        # Measured on both voices: the plain form is said figure by figure, and
        # with commas for the hyphens the parts were read as thousands.
        self.assertEqual(render.render("03-1234-5678", "ja"), "03-1234-5678。")
        # A wide hyphen, or the long-vowel mark typed for one, becomes the plain one.
        self.assertEqual(render.render("03ー1234ー5678", "ja"), "03-1234-5678。")
        self.assertEqual(render.render("０３－１２３４－５６７８", "ja"), "03-1234-5678。")
        # An address is read with の, a score with 対.
        self.assertEqual(render.render("丸の内1-2-3", "ja"), "丸の内1-2-3。")
        self.assertEqual(render.render("試合は3-2で勝ち", "ja"), "試合は3-2で勝ち。")
        # With a comma in it, Wi-Fi was two words.
        self.assertEqual(render.render("Wi-Fi に接続します", "ja"), "Wi-Fi に接続します。")
        self.assertEqual(render.render("COVID-19", "ja"), "COVID-19。")
        # Between two Japanese words a hyphen is still a break.
        self.assertEqual(render.render("ブラウザ-拡張", "ja"), "ブラウザ、拡張。")

    def test_a_decimal_keeps_its_point_and_a_version_says_its_parts(self):
        # Measured on both voices: 3.14 is read さんてんいちよん, and 3点14 さんてんじゅうよん.
        self.assertEqual(render.render("円周率は3.14です", "ja"), "円周率は3.14です。")
        self.assertEqual(render.render("1,234.56円", "ja"), "1,234.56円。")
        # One voice skips a wide point between narrow figures.
        self.assertEqual(render.render("32．3度です", "ja"), "32.3度です。")
        self.assertEqual(render.render("３２．３度", "ja"), "３２.３度。")
        # No decimal here: each part is a number of its own.
        self.assertEqual(render.render("v2.4.1 を使います", "ja"), "v2点4点1 を使います。")
        self.assertEqual(render.render("192.168.1.1", "ja"), "192点168点1点1。")

    def test_a_date_with_points_is_said_as_a_date(self):
        self.assertEqual(render.render("2026.11.22 発売", "ja"), "2026年11月22日発売。")
        self.assertEqual(render.render("２０２６．１１．２２（日）", "ja"), "２０２６年１１月２２日日曜日。")
        # Not dates: a version, a month that does not exist, a year of no calendar in use.
        self.assertEqual(render.render("v2026.11.22", "ja"), "v2026点11点22。")
        self.assertEqual(render.render("2026.13.40", "ja"), "2026点13点40。")
        self.assertEqual(render.render("1234.5.6", "ja"), "1234点5点6。")

    def test_a_minus_sign_is_said(self):
        # Left out, it would turn a loss into a gain.
        self.assertEqual(render.render("前年比 ▲3.2%", "ja"), "前年比、マイナス3.2%。")
        self.assertEqual(render.render("△1,200円の赤字", "ja"), "マイナス1,200円の赤字。")
        self.assertEqual(render.render("気温は-5度", "ja"), "気温はマイナス5度。")
        self.assertEqual(render.render("最低気温 −5℃", "ja"), "最低気温、マイナス5度。")
        self.assertEqual(render.render("-5〜-3度", "ja"), "マイナス5からマイナス3度。")
        # A triangle before a date or a word is a bullet, and so is a hyphen with a space after it.
        self.assertEqual(render.render("▲2026年の予定", "ja"), "2026年の予定。")
        self.assertEqual(render.render("▲ページの先頭へ", "ja"), "ページの先頭へ。")
        self.assertEqual(render.render("- 3件あります", "ja"), "3件あります。")
        # Between two figures or after a letter a hyphen joins: it is no minus.
        self.assertEqual(render.render("GPT-4 を使う", "ja"), "GPT-4 を使う。")

    def test_a_range_rises(self):
        self.assertEqual(render.render("10-12時", "ja"), "10から12時。")
        # 3-2 is a score or a section, and 1-2-3 an address.
        self.assertNotIn("から", render.render("第3-2節と丸の内1-2-3", "ja"))

    def test_a_tab_is_a_break(self):
        self.assertEqual(render.render("営業利益\t△1,200\t△800", "ja"), "営業利益、マイナス1,200、マイナス800。")
        self.assertEqual(render.render("時刻:\t02:22", "ja"), "時刻：02:22。")

    def test_units_currency_and_signs_are_said_in_words(self):
        self.assertEqual(render.render("荷物は 5㎏ で、棚の面積は 10㎡ です。", "ja"),
                         "荷物は 5キログラムで、棚の面積は 10平方メートルです。")
        self.assertEqual(render.render("5㎏ と 10㎡ と 30℃", "ja"), "5キログラムと 10平方メートルと 30度。")
        self.assertEqual(render.render("㈱サンプル", "ja"), "株式会社サンプル。")
        self.assertEqual(render.render("350ms", "ja"), "350ミリ秒。")
        self.assertEqual(render.render("$5 と €5 と ¥1,000", "ja"), "5ドルと 5ユーロと 1,000円。")
        self.assertEqual(render.render("送信+受信", "ja"), "送信プラス受信。")

    def test_list_numbers_are_said(self):
        self.assertEqual(render.render("1. 設定を開く\n2. 保存する", "ja"), "1、設定を開く。 2、保存する。")
        self.assertEqual(render.render("① 成功\n② 失敗", "ja"), "1、成功。 2、失敗。")

    def test_dots_and_arrows_are_breaks(self):
        self.assertEqual(render.render("うーん・・・わかりました", "ja"), "うーん…わかりました。")
        self.assertEqual(render.render("入力 → 検証 → 保存", "ja"), "入力、検証、保存。")

    def test_inline_it_words_are_said_in_katakana(self):
        self.assertEqual(plain(render.render("`npm install` を実行します", "ja")), "npm install を実行します。")

    def test_a_path_in_the_prose_is_this_as_it_is_in_code(self):
        self.assertEqual(plain(render.render("src/auth/session.py を修正", "ja")), "こちら を修正。")
        self.assertEqual(plain(render.render("ファイルは ~/.claude/settings.json です", "ja")),
                         "ファイルは こちら です。")
        self.assertEqual(plain(render.render("ドキュメントは docs/ にあります。", "ja")),
                         "ドキュメントは こちら にあります。")
        # Japanese text right after an address or a path is not taken along with it.
        self.assertEqual(plain(render.render("詳しくはhttps://example.com/docsを見てください。", "ja")),
                         "詳しくは こちら を見てください。")
        self.assertEqual(plain(render.render("ファイルはsrc/auth/session.pyを修正", "ja")), "ファイルは こちら を修正。")
        # Not paths: a choice, a fraction and a date keep their marks; so does a file name without a folder.
        self.assertEqual(render.render("ON/OFF と 9/10", "ja"), "ON/OFF と 9、10。")
        # A slash inside a Latin term is left to the voice: with a break, km/h lost its meaning.
        self.assertEqual(render.render("時速100km/h、TCP/IP と I/O", "ja"), "時速100km/h、TCP/IP と I/O。")
        self.assertEqual(render.render("送信/受信", "ja"), "送信、受信。")
        self.assertEqual(render.render("Node.js v20.11.1 を使います", "ja"), "Node.js v20点11点1 を使います。")

    def test_a_wave_dash_after_a_word_is_left_alone(self):
        self.assertEqual(render.render("よろしく〜。", "ja"), "よろしく〜。")


@LATER
class LiteralInOtherLanguagesTest(unittest.TestCase):
    """The rule for a literal in code marks, an address and a path is the same in every language."""

    WORDS = {
        "ja": ("こちら", "こちら"), "zh": ("这个", "这些"), "zh-Hant": ("這個", "這些"), "ko": ("이것", "이것들"),
        "es": ("esto", "estos"), "fr": ("ceci", "ceux-ci"), "de": ("dies", "diese"), "pt": ("isto", "estes"),
        "it": ("questo", "questi"),
    }

    def say(self, source, language):
        return plain(render.render(source, language))

    # One test for each line of the readings that were agreed.

    def test_a_place_or_a_number_after_the_placeholder(self):
        cases = {
            ("`config.json` を開いてください。", "ja"): "こちら を開いてください。",
            ("`src/` 内のファイルはそのままです。", "ja"): "ここのファイルはそのままです。",
            ("`src/` の中のファイルを確認しました。", "ja"): "この中のファイルを確認しました。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(plain(render.render(source, language)), expected, (source, language))

    def test_pieces_joined_by_the_languages_own_word_are_said_once(self):
        self.assertEqual(render.render("`a/` と `b/` を確認してください。", "ja"),
                         "こちら [[slnc 300]] を確認してください。")
        self.assertEqual(render.render("打开 `a/` 和 `b/` 就行了。", "zh"),
                         "打开 这些 [[slnc 300]] 就行了。")

    def test_japanese_a_path(self):
        out = render.render("設定を開いて、`src/auth/session.py` を編集します。", "ja")
        self.assertEqual(plain(out), "設定を開いて、 こちら を編集します。")
        self.assertIn("こちら [[slnc 300]] を編集します。", out)

    def test_japanese_a_flag_and_a_plain_command(self):
        out = render.render("次に `make test` を実行し、`--force` は使いません。", "ja")
        self.assertEqual(plain(out), "次に make test を実行し、 こちら は使いません。")
        self.assertIn("こちら [[slnc 300]] は使いません。", out)

    def test_japanese_a_bare_address(self):
        out = render.render("詳しくは https://example.com/docs を見てください。", "ja")
        self.assertEqual(plain(out), "詳しくは こちら を見てください。")
        self.assertIn("こちら [[slnc 300]] を見てください。", out)

    def test_japanese_plain_literals_are_read(self):
        self.assertEqual(self.say("`summary_min_chars` を `280` にします。", "ja"), "summary min chars を 280 にします。")

    def test_chinese_a_file_and_a_plain_command(self):
        out = render.render("打开 `config.json`，然后运行 `npm install`。", "zh")
        self.assertEqual(plain(out), "打开 这个， 然后运行 npm install。")
        # The short pause after "this" comes after the comma that follows it, and none stands before the full stop.
        self.assertIn("这个，", out)
        self.assertRegex(out, "这个， \\[\\[slnc 300\\]\\]然后")
        self.assertNotRegex(out, "\\[\\[slnc \\d+\\]\\]\\s*。")

    def test_spanish_a_path_a_plain_command_and_a_flag(self):
        out = render.render("Abre `src/auth/session.py` y ejecuta `make test` con `--force`.", "es")
        self.assertEqual(plain(out), "Abre esto y ejecuta make test con esto.")
        self.assertIn("Abre esto [[slnc 300]] y ejecuta", out)

    # The same words in every language.

    def test_each_language_says_its_own_word_for_this_and_for_these_and_names_nothing(self):
        for language, (this, these) in self.WORDS.items():
            for source in ("`--force`", "`src/auth/session.py`", "`https://example.com`", "src/auth/",
                           "https://example.com/docs", "`$HOME`", "`a1b2c3d`"):
                said = plain(render.render(source, language))
                self.assertEqual(said.rstrip("。."), this, (language, source, said))
            several = plain(render.render("`--a`, `--b`", language))
            self.assertEqual(several.rstrip("。."), these, language)

    def test_a_language_without_a_pack_says_only_a_pause_for_this(self):
        out = render.render("Запустите `--force` и `make test`.", "ru")
        self.assertEqual(plain(out), "Запустите и make test.")
        self.assertNotIn("this", out)

    def test_plain_literals_are_read_in_every_language_with_the_it_words_of_the_pack(self):
        for language in self.WORDS:
            said = self.say("`make test` y `summary_min_chars` y `280`", language)
            self.assertIn("make test", said, language)
            self.assertIn("summary min chars", said, language)
            self.assertIn("280", said, language)
        self.assertEqual(plain(render.render("`npm install` を実行します", "ja")), "npm install を実行します。")
        self.assertEqual(self.say("`JSON` と `install_now`", "ja"), "ジェイソン と インストール now。")

    def test_several_in_a_row_are_these_but_there_is_no_and_or_or_in_another_language(self):
        self.assertEqual(self.say("`--a` `--b` を使います。", "ja"), "こちら を使います。")
        self.assertEqual(self.say("`--a`、`--b` を使います。", "ja"), "こちら を使います。")
        self.assertEqual(self.say("Abre `a.py` y `b.py` ahora.", "es"), "Abre esto y esto ahora.")
        self.assertEqual(self.say("Abre `a.py`, `b.py` ahora.", "es"), "Abre estos ahora.")

    def test_no_determiner_is_dropped_in_another_language(self):
        # "a" is a word of Spanish and "the" of nothing but English: only the English rule has a list.
        self.assertEqual(self.say("Voy a `--force` ahora.", "es"), "Voy a esto ahora.")
        self.assertEqual(self.say("Il a `--force` ici.", "fr"), "Il a ceci ici.")

    def test_a_bare_address_or_path_is_left_out_in_every_language_and_words_with_a_slash_stay(self):
        for language, (this, _these) in self.WORDS.items():
            said = plain(render.render("X https://example.com/docs Y src/auth/ Z", language))
            self.assertIn(this, said, language)
            self.assertNotIn("example", said, language)
            self.assertNotIn("auth", said, language)
        self.assertEqual(render.render("ON/OFF と TCP/IP と km/h", "ja"), "ON/OFF と TCP/IP と km/h。")
        self.assertEqual(self.say("Usa on/off y TCP/IP.", "es"), "Usa on/off y TCP/IP.")

    def test_a_line_that_is_only_a_literal_is_not_dropped(self):
        self.assertEqual(self.say("- `--force`\n- `--dry-run`", "ja"), "こちら こちら。")
        self.assertEqual(self.say("`--force`", "zh"), "这个。")
        self.assertEqual(self.say("(`--force`) と書きます。", "ja"), "と書きます。")

    def test_a_japanese_comma_after_this_keeps_its_pause_after_it(self):
        out = render.render("`src/a.py`、`x`。", "ja")
        self.assertIn("こちら、", out)
        self.assertNotRegex(out, "\\[\\[slnc \\d+\\]\\]\\s*[、。]")


@LATER
class ChunkTest(unittest.TestCase):
    def test_sentences_split_without_spaces(self):
        chunks = vc_controller._chunks("修正しました。テストは成功しました！次に進みますか？ はい。")
        self.assertEqual(chunks, ["修正しました。", "テストは成功しました！", "次に進みますか？", "はい。"])

    def test_title_stops_at_the_first_sentence(self):
        self.assertEqual(vc_controller._title("修正しました。テストは成功しました。"), "修正しました。")
        self.assertEqual(vc_controller._title("Done here. More follows."), "Done here.")

    def test_a_japanese_sentence_is_not_cut_at_a_full_stop(self):
        text = "手順 1. を実行して、2. を確認します。本当? はい! 次へ。"
        self.assertEqual(vc_controller._chunks(text, "ja"),
                         ["手順 1. を実行して、2. を確認します。", "本当?", "はい!", "次へ。"])
        self.assertEqual(vc_controller._title(text, "ja"), "手順 1. を実行して、2. を確認します。")
        self.assertEqual(vc_controller._chunks("版本 3. 已发布。请更新。", "zh"), ["版本 3. 已发布。", "请更新。"])
        # In an English reading a full stop ends the sentence, as before.
        self.assertEqual(vc_controller._chunks("Step 1. is done. Go on.", "en"), ["Step 1.", "is done.", "Go on."])


if __name__ == "__main__":
    unittest.main()
