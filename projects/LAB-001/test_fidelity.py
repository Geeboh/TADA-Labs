import struct
import tempfile
import unittest
from pathlib import Path

from benchmark import advertised_option, codec_evidence, creation_options, read_libtiff_metadata
from osgeo import gdal, osr


class FidelityRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.gdal_options = {
            key: gdal.GetConfigOption(key)
            for key in ("GDAL_PAM_ENABLED", "GDAL_TIFF_INTERNAL_MASK")
        }
        self.addCleanup(self.restore_gdal_options)
        gdal.SetConfigOption("GDAL_PAM_ENABLED", "NO")
        gdal.SetConfigOption("GDAL_TIFF_INTERNAL_MASK", "YES")
        self.spatial_ref = osr.SpatialReference()
        self.spatial_ref.ImportFromEPSG(28355)
        self.projection = self.spatial_ref.ExportToWkt()
        self.geotransform = (500000.0, 2.0, 0.0, 6000000.0, 0.0, -2.0)

    def restore_gdal_options(self):
        for key, value in self.gdal_options.items():
            gdal.SetConfigOption(key, value)

    def assert_roundtrips(self, raw, data_type, nodata, mask, width, height, codecs):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="lab001-fidelity-", dir=root) as directory:
            source = gdal.GetDriverByName("MEM").Create("", width, height, 1, data_type)
            source.SetGeoTransform(self.geotransform)
            source.SetProjection(self.projection)
            band = source.GetRasterBand(1)
            band.WriteRaster(0, 0, width, height, buf_string=raw, buf_type=data_type)
            band.CreateMaskBand(gdal.GMF_PER_DATASET)
            band.GetMaskBand().WriteRaster(0, 0, width, height, buf_string=mask, buf_type=gdal.GDT_Byte)
            band.SetNoDataValue(nodata)
            band.SetScale(0.125)
            band.SetOffset(17.0)
            band.SetUnitType("metre")

            for name, options in codecs:
                with self.subTest(codec=name):
                    settings = dict(option.split("=", 1) for option in options)
                    path = Path(directory) / f"{name}.tif"
                    output = gdal.Translate(
                        str(path), source, format="GTiff",
                        creationOptions=["TILED=YES", "BLOCKXSIZE=16", "BLOCKYSIZE=16", *options],
                    )
                    self.assertIsNotNone(output)
                    output = None
                    decoded = gdal.Open(str(path), gdal.GA_ReadOnly)
                    self.assertIsNotNone(decoded)
                    result = decoded.GetRasterBand(1)
                    image_structure = decoded.GetMetadata("IMAGE_STRUCTURE") or {}
                    self.assertEqual(image_structure.get("COMPRESSION"), settings["COMPRESS"])
                    if "PREDICTOR" in settings:
                        self.assertEqual(image_structure.get("PREDICTOR"), settings["PREDICTOR"])
                    self.assertEqual((decoded.RasterXSize, decoded.RasterYSize), (width, height))
                    self.assertEqual(result.DataType, data_type)
                    self.assertEqual(result.ReadRaster(0, 0, width, height, buf_type=data_type), raw)
                    self.assertEqual(result.GetMaskBand().ReadRaster(0, 0, width, height, buf_type=gdal.GDT_Byte), mask)
                    self.assertEqual(result.GetNoDataValue(), nodata)
                    self.assertEqual(result.GetScale(), 0.125)
                    self.assertEqual(result.GetOffset(), 17.0)
                    self.assertEqual(result.GetUnitType(), "metre")
                    self.assertEqual(decoded.GetGeoTransform(), self.geotransform)
                    self.assertEqual(decoded.GetProjection(), self.projection)
                    decoded = None
                    for suffix in (".msk", ".aux.xml", ".ovr"):
                        self.assertFalse(Path(f"{path}{suffix}").exists(), f"unexpected sidecar: {path}{suffix}")
            source = None
    def test_libtiff_reads_actual_none_compression_tag(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="lab001-none-tag-", dir=root) as directory:
            source = gdal.GetDriverByName("MEM").Create("", 16, 16, 1, gdal.GDT_Float32)
            source.GetRasterBand(1).WriteRaster(0, 0, 16, 16, struct.pack("=256f", *range(256)), buf_type=gdal.GDT_Float32)
            path = Path(directory) / "none.tif"
            output = gdal.Translate(str(path), source, format="GTiff", creationOptions=["COMPRESS=NONE"])
            self.assertIsNotNone(output)
            output = None
            evidence = read_libtiff_metadata(path)
            if not evidence.get("available"):
                self.skipTest("optional libtiff interface unavailable")
            self.assertIn("libtiff_version", evidence)
            self.assertIn("libtiff_version_status", evidence)
            self.assertEqual(evidence["compression_tag_259"], 1)
            codec = codec_evidence({"COMPRESS": "NONE"}, {}, advertised=True, tiff=evidence)
            self.assertEqual(codec["status"], "matched")
            self.assertEqual(codec["stored_compression_source"], "TIFF_TAG")
            source = None

    def test_lerc_zero_and_nonzero_controls_when_advertised(self):
        driver = gdal.GetDriverByName("GTiff")
        advertised = creation_options(driver, gdal)
        values = [index * 0.1 + (index % 7) * 0.013 for index in range(1024)]
        raw = struct.pack("=1024f", *values)
        records = []
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="lab001-lerc-controls-", dir=root) as directory:
            source = gdal.GetDriverByName("MEM").Create("", 32, 32, 1, gdal.GDT_Float32)
            source.GetRasterBand(1).WriteRaster(0, 0, 32, 32, raw, buf_type=gdal.GDT_Float32)
            for compression in ("LERC", "LERC_ZSTD"):
                for error in ("0", "0.25"):
                    with self.subTest(codec=compression, max_z_error=error):
                        options = {"COMPRESS": compression, "MAX_Z_ERROR": error}
                        name = f"{compression}-{error}"
                        if not advertised_option(options, advertised):
                            records.append({"candidate": name, "status": "unsupported"})
                            continue
                        path = Path(directory) / f"{name}.tif"
                        output = gdal.Translate(
                            str(path), source, format="GTiff",
                            creationOptions=[f"{key}={value}" for key, value in options.items()],
                        )
                        self.assertIsNotNone(output)
                        output = None
                        decoded = gdal.Open(str(path), gdal.GA_ReadOnly)
                        self.assertIsNotNone(decoded)
                        structure = decoded.GetMetadata("IMAGE_STRUCTURE") or {}
                        self.assertEqual(structure.get("COMPRESSION"), compression)
                        tag_evidence = read_libtiff_metadata(path)
                        if tag_evidence.get("available"):
                            self.assertEqual(tag_evidence["compression_tag_259"], 34887)
                        stored_error = structure.get("MAX_Z_ERROR")
                        if stored_error is not None:
                            self.assertEqual(float(stored_error), float(error))
                        reversibility = structure.get("COMPRESSION_REVERSIBILITY")
                        if error == "0" and reversibility is not None:
                            self.assertEqual(reversibility, "LOSSLESS")
                        exact = decoded.GetRasterBand(1).ReadRaster(0, 0, 32, 32, buf_type=gdal.GDT_Float32) == raw
                        decoded = None
                        records.append({"candidate": name, "status": "exact" if exact else "non_exact"})
                        self.assertEqual(exact, error == "0", name)
            self.assertEqual(
                [record["status"] for record in records],
                [("exact" if error == "0" else "non_exact") if advertised_option(
                    {"COMPRESS": codec, "MAX_Z_ERROR": error}, advertised)
                 else "unsupported" for codec in ("LERC", "LERC_ZSTD") for error in ("0", "0.25")],
            )
            source = None


    def test_float32_special_bits_and_metadata_roundtrip(self):
        nodata_bits = struct.unpack("=I", struct.pack("=f", -9999.0))[0]
        bits = [
            0x00000000, 0x80000000, 0x7FC12345, 0x7F800000, 0xFF800000,
            0x00000001, 0x7F7FFFFF, 0xFF7FFFFF, nodata_bits, 0x3F800000,
            0xBF800000, 0x00800000,
        ]
        raw = struct.pack("=" + "I" * len(bits), *bits)
        mask = bytearray(b"\xff" * len(bits))
        mask[8] = 0
        self.assert_roundtrips(
            raw, gdal.GDT_Float32, -9999.0, bytes(mask), 4, 3,
            (("LZW", ["COMPRESS=LZW"]), ("DEFLATE", ["COMPRESS=DEFLATE"]),
             ("ZSTD", ["COMPRESS=ZSTD"]), ("PREDICTOR3_ZSTD", ["COMPRESS=ZSTD", "PREDICTOR=3"])),
        )

    def test_int32_boundaries_roundtrip_with_predictor2(self):
        nodata = -123456789
        values = [-2147483648, -2147483647, -1, 0, 1, 2147483646, 2147483647, nodata]
        raw = struct.pack("=" + "i" * len(values), *values)
        mask = bytearray(b"\xff" * len(values))
        mask[-1] = 0
        self.assert_roundtrips(
            raw, gdal.GDT_Int32, float(nodata), bytes(mask), len(values), 1,
            (("LZW", ["COMPRESS=LZW"]), ("DEFLATE", ["COMPRESS=DEFLATE"]),
             ("ZSTD", ["COMPRESS=ZSTD"]), ("PREDICTOR2_ZSTD", ["COMPRESS=ZSTD", "PREDICTOR=2"])),
        )


if __name__ == "__main__":
    unittest.main()
