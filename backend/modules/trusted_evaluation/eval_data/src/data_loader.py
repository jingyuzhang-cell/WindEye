# data_loader.py
import os
import pandas as pd


class CSVDataLoader:
    """支持多编码、多分隔符、自动缺失值填充的 CSV 读取器"""
    SUPPORTED_ENCODINGS = ["utf-8", "utf-8-sig", "gbk", "gb2312", "latin-1"]
    SUPPORTED_SEPARATORS = [",", ";", "\t", "|"]

    def __init__(self, fillna: bool = True, verbose: bool = True):
        self.fillna = fillna
        self.verbose = verbose

    def load(self, file_path: str, encoding: str = None, sep: str = None,
             nrows: int = None) -> pd.DataFrame:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在：{file_path}")

        encodings_to_try = [encoding] if encoding else self.SUPPORTED_ENCODINGS
        with open(file_path, "rb") as f:
            head = f.read(256 * 1024)
        used_encoding = None
        for enc in encodings_to_try:
            try:
                head.decode(enc)
                used_encoding = enc
                break
            except UnicodeDecodeError as e:
                if e.reason == "unexpected end of data":
                    used_encoding = enc
                    break
                continue
            except UnicodeError:
                continue
        if used_encoding is None:
            raise ValueError(f"无法识别文件编码，已尝试：{encodings_to_try}")

        if sep is None:
            head_text = head.decode(used_encoding, errors="ignore")
            first_line = head_text.splitlines()[0] if head_text.strip() else ""
            sep = max(self.SUPPORTED_SEPARATORS, key=lambda s: first_line.count(s))
            if first_line.count(sep) == 0:
                sep = ","

        try:
            df = pd.read_csv(file_path, sep=sep, encoding=used_encoding, nrows=nrows)
        except pd.errors.EmptyDataError:
            raise ValueError(f"CSV 文件为空（无任何数据可解析）：{file_path}") from None
        except UnicodeDecodeError as e:
            raise ValueError(
                f"文件按探测编码 {used_encoding} 解析失败（疑为混合编码文件，请在调用时用 encoding= 显式指定）：{e}"
            ) from e

        if self.fillna:
            df = self._fill_missing(df)

        if self.verbose:
            self._print_summary(df, file_path, used_encoding, sep)

        return df

    def _fill_missing(self, df: pd.DataFrame) -> pd.DataFrame:
        for col in df.columns:
            if df[col].isnull().sum() == 0:
                continue
            if pd.api.types.is_numeric_dtype(df[col]):
                med = df[col].median()
                if pd.isna(med):
                    # 整列缺失：无中位数可填。填 0 使其成为常数列
                    df[col] = df[col].fillna(0.0)
                else:
                    df[col] = df[col].fillna(med)
            else:
                mode_val = df[col].mode()
                df[col] = df[col].fillna(mode_val.iloc[0] if len(mode_val) > 0 else "Unknown")
        return df

    def _print_summary(self, df: pd.DataFrame, path: str, enc: str, sep: str):
        print("=" * 70)
        print(f"文件路径：{path}")
        print(f"识别编码：{enc}    分隔符：{repr(sep)}")
        print(f"数据规模：{df.shape[0]} 行 × {df.shape[1]} 列")
        print(f"列名列表：{list(df.columns)}")
        missing = df.isnull().sum()
        missing = missing[missing > 0]
        print(f"缺失值统计：")
        if len(missing) == 0:
            print("  （无缺失值）")
        else:
            for col, cnt in missing.items():
                print(f"  {col}: {cnt} 个缺失值（已自动填充）")
        print(f"前 3 行预览：")
        print(df.head(3).to_string(index=False))
        print("=" * 70)
        print()