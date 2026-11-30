import unittest

from app.providers.directory import DirectoryError, parse_official_staff_table


class OfficialStaffTableTests(unittest.IsolatedAsyncioTestCase):
    def test_reads_position_column_not_academic_degree_or_title(self):
        html = """
        <html><body><table>
          <tr><th>№</th><th>Фамилия, имя, отчество (при наличии) педагогического работника</th>
              <th>Занимаемая должность (должности)</th><th>Учёная степень (при наличии)</th>
              <th>Учёное звание (при наличии)</th></tr>
          <tr><td>1</td><td><a href="/sveden/employees/pps/ablova.html">Аблова Наталья Алексеевна</a></td><td>Старший преподаватель</td>
              <td>Кандидат филологических наук</td><td>Доцент</td></tr>
          <tr><td>2</td><td>Аврунев Евгений Ильич</td><td>Доцент, Профессор (совместитель)</td>
              <td>Кандидат технических наук</td><td>Доцент</td></tr>
        </table></body></html>
        """
        rows = parse_official_staff_table(html)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Аблова Наталья Алексеевна")
        self.assertEqual(rows[0]["position"], "Старший преподаватель")
        self.assertEqual(rows[0]["url"], "https://sgugit.ru/sveden/employees/pps/ablova.html")
        self.assertEqual(rows[1]["position"], "Доцент, Профессор (совместитель)")
        self.assertEqual(rows[1]["url"], "")

    def test_rejects_unexpected_or_empty_table(self):
        with self.assertRaises(DirectoryError):
            parse_official_staff_table("<table><tr><th>ФИО</th><th>Учёное звание</th></tr></table>")

    def test_skips_rows_without_position_or_valid_name(self):
        html = """
        <table>
          <tr><th>№</th><th>Фамилия, имя, отчество (при наличии) педагогического работника</th>
              <th>Занимаемая должность (должности)</th></tr>
          <tr><td>1</td><td>Иванов Иван Иванович</td><td></td></tr>
          <tr><td>2</td><td>Новости сайта</td><td>Доцент</td></tr>
          <tr><td>3</td><td>Петров Петр Петрович</td><td>Ассистент</td></tr>
        </table>
        """
        self.assertEqual(parse_official_staff_table(html),
                         [{"name": "Петров Петр Петрович", "position": "Ассистент", "url": ""}])

    async def test_repository_persists_positions_without_erasing_units(self):
        from app.db.core import Database
        from app.db.repo import Repo
        from app.db.schema import migrate

        db = Database("sqlite:///:memory:")
        await db.connect()
        try:
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            await repo.replace_directory(
                [{"name": "Иванов Иван Иванович", "unit": "Кафедра геодезии", "url": "", "position": ""}],
                [{"name": "Кафедра геодезии", "room": "каб. 215", "url": ""}],
            )
            changed = await repo.update_staff_positions([
                {"name": "Иванов Иван Иванович", "position": "Старший преподаватель", "url": "https://sgugit.ru/pps/ivanov/", "unit": "Кафедра геодезии", "unit_url": "https://sgugit.ru/kafedry/geodezii/"},
                {"name": "Петров Петр Петрович", "position": "Доцент"},
            ])
            self.assertEqual(changed, 2)
            ivanov = await db.fetchone("SELECT * FROM staff WHERE name = ?", "Иванов Иван Иванович")
            petrov = await db.fetchone("SELECT * FROM staff WHERE name = ?", "Петров Петр Петрович")
            self.assertEqual(ivanov["position"], "Старший преподаватель")
            self.assertEqual(ivanov["unit"], "Кафедра геодезии")
            self.assertEqual(ivanov["url"], "https://sgugit.ru/pps/ivanov/")
            self.assertEqual(petrov["position"], "Доцент")
            unit = await db.fetchone("SELECT * FROM units WHERE name = ?", "Кафедра геодезии")
            self.assertEqual(unit["room"], "каб. 215")
            self.assertEqual(unit["url"], "https://sgugit.ru/kafedry/geodezii/")
        finally:
            await db.close()


if __name__ == "__main__":
    unittest.main()
