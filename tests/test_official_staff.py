import unittest

from app.providers.directory import DirectoryError, parse_official_staff_table


class OfficialStaffTableTests(unittest.TestCase):
    def test_reads_position_column_not_academic_degree_or_title(self):
        html = """
        <html><body><table>
          <tr><th>№</th><th>Фамилия, имя, отчество (при наличии) педагогического работника</th>
              <th>Занимаемая должность (должности)</th><th>Учёная степень (при наличии)</th>
              <th>Учёное звание (при наличии)</th></tr>
          <tr><td>1</td><td><a>Аблова Наталья Алексеевна</a></td><td>Старший преподаватель</td>
              <td>Кандидат филологических наук</td><td>Доцент</td></tr>
          <tr><td>2</td><td>Аврунев Евгений Ильич</td><td>Доцент, Профессор (совместитель)</td>
              <td>Кандидат технических наук</td><td>Доцент</td></tr>
        </table></body></html>
        """
        rows = parse_official_staff_table(html)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], {"name": "Аблова Наталья Алексеевна", "position": "Старший преподаватель"})
        self.assertEqual(rows[1]["position"], "Доцент, Профессор (совместитель)")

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
                         [{"name": "Петров Петр Петрович", "position": "Ассистент"}])


if __name__ == "__main__":
    unittest.main()
