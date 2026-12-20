"""Closed-surface import, regular XYZ cell centers and isosurface export."""
import base64
from io import BytesIO
import itertools
import math
from pathlib import Path
import tempfile
from zipfile import ZipFile

import numpy as np
from lxml import etree
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy, numpy_to_vtkIdTypeArray

from .compute import LIMITS


def triangles(vertices, faces):
    v = np.asarray(vertices, dtype=float)
    f = np.asarray(faces, dtype=np.int64)
    if (v.ndim != 2 or v.shape[1] != 3 or not np.isfinite(v).all() or
            f.ndim != 2 or f.shape[1] != 3 or f.min() < 0 or f.max() >= len(v)):
        raise ValueError("Invalid mesh indices or vertices")
    pts = vtk.vtkPoints()
    pts.SetData(numpy_to_vtk(v, deep=True))
    polys = vtk.vtkCellArray()
    polys.SetData(numpy_to_vtkIdTypeArray(np.arange(len(f)+1, dtype=np.int64)*3, deep=True),
                  numpy_to_vtkIdTypeArray(f.ravel(), deep=True))
    obj = vtk.vtkPolyData()
    obj.SetPoints(pts)
    obj.SetPolys(polys)
    return obj


def read_3mf(data):
    with ZipFile(BytesIO(data)) as z:
        models = [i for i in z.infolist() if i.filename.lower().endswith(".model")]
        if len(models) != 1 or models[0].file_size > 48_000_000:
            raise ValueError("Expected a single 3MF core model under 48 MB")
        root = etree.fromstring(z.read(models[0]), etree.XMLParser(resolve_entities=False,
                                                                  no_network=True))
    unit = dict(micron=.001, millimeter=1, centimeter=10, inch=25.4, foot=304.8, meter=1000)
    scale = unit[root.get("unit", "millimeter")]
    objs = {o.get("id"): o for o in root.findall("{*}resources/{*}object")}
    verts, faces = [], []
    count = 0

    def add(item, parent, depth):
        nonlocal count
        count += 1
        if depth > 32 or count > 10000:
            raise ValueError("Excessive 3MF component nesting")
        mat = np.eye(4)
        if "transform" in item.attrib:
            mat[:, :3] = np.array(item.get("transform").split(), float).reshape(4, 3)
        transform = mat @ parent
        obj = objs[item.get("objectid")]
        mesh = obj.find("{*}mesh")
        if mesh is None:
            for child in obj.findall("{*}components/{*}component"):
                add(child, transform, depth+1)
            return
        n = len(verts)
        for v in mesh.findall("{*}vertices/{*}vertex"):
            verts.append((np.array([*map(float, (v.get(k) for k in "xyz")), 1]) @ transform)[:3])
        for t in mesh.findall("{*}triangles/{*}triangle"):
            indices = [int(t.get(k)) for k in ("v1", "v2", "v3")]
            if min(indices) < 0 or n + max(indices) >= len(verts):
                raise ValueError("Bad 3MF triangle")
            faces.append([n+i for i in indices])
        if max(len(faces), len(verts)) > 1000000:
            raise ValueError("3MF too large")

    for item in root.findall("{*}build/{*}item"):
        add(item, np.eye(4), 0)
    return triangles(np.asarray(verts)*scale, faces)


def closed(obj, tol=0, limit=1_000_000):
    tri = vtk.vtkTriangleFilter()
    tri.SetInputData(obj)
    tri.PassLinesOff()
    tri.PassVertsOff()
    clean = vtk.vtkCleanPolyData()
    clean.SetInputConnection(tri.GetOutputPort())
    clean.SetAbsoluteTolerance(tol)
    clean.ToleranceIsAbsoluteOn()
    clean.ConvertPolysToLinesOff()
    clean.Update()
    mesh = clean.GetOutput()
    if not 4 <= mesh.GetNumberOfPolys() <= limit or not np.isfinite(
            vtk_to_numpy(mesh.GetPoints().GetData())).all():
        raise ValueError(f"Expected a solid with 4 to {limit:,} triangles")
    edges = vtk.vtkFeatureEdges()
    edges.SetInputData(mesh)
    edges.FeatureEdgesOff()
    edges.ManifoldEdgesOff()
    edges.Update()
    if edges.GetOutput().GetNumberOfCells():
        raise ValueError("Open or non-manifold mesh. Repair it and export a closed solid.")
    return mesh


def read_step(file, pitch):
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    if reader.ReadFile(str(file)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError("STEP could not be transferred")
    shape = reader.OneShape()
    if not TopExp_Explorer(shape, TopAbs_SOLID).More():
        raise ValueError("STEP contains no solids")
    mesher = BRepMesh_IncrementalMesh(shape, min(.02, pitch/8), False, .12, False)
    if not mesher.IsDone():
        raise ValueError("STEP tessellation failed")
    vertices, faces = [], []
    it = TopExp_Explorer(shape, TopAbs_FACE)
    while it.More():
        face = TopoDS.Face_s(it.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbTriangles()+len(faces) > 1000000:
            raise ValueError("Missing or oversized STEP triangulation")
        transform = loc.Transformation()
        offset = len(vertices)-1
        for i in range(1, tri.NbNodes()+1):
            vertices.append(tri.Node(i).Transformed(transform).Coord())
        reverse = face.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles()+1):
            a, b, c = (x+offset for x in tri.Triangle(i).Get())
            faces.append((a, c, b) if reverse else (a, b, c))
        it.Next()
    return closed(triangles(vertices, faces), 1e-6)


def read(name, data, pitch):
    ext = Path(name).suffix.lower()
    if ext == ".3mf":
        return closed(read_3mf(data))
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / ("part"+ext)
        file.write_bytes(data)
        if ext in (".step", ".stp"):
            return read_step(file, pitch)
        if ext not in (".obj", ".stl"):
            raise ValueError("Use STEP, STL, OBJ or 3MF")
        reader = vtk.vtkOBJReader() if ext == ".obj" else vtk.vtkSTLReader()
        reader.SetFileName(str(file))
        reader.Update()
        return closed(reader.GetOutput())


def demo(role, example_tool="cylinder"):
    if role == "stock":
        source = vtk.vtkCubeSource()
        source.SetBounds(-6, 6, -4, 4, -2, 0)
        source.Update()
        return closed(source.GetOutput())
    # The old shoulder remains available for reopening earlier projects.
    profile = ([(1., 0), (1., 4)] if example_tool == "cylinder" else
               [(.95, 0), (.95, 1.6), (1.45, 1.95), (1.45, 4)])
    n = 48
    vertices = [(r*math.cos(i*math.tau/n), r*math.sin(i*math.tau/n), z)
                for r, z in profile
                for i in range(n)]
    top = n*(len(profile)-1)
    faces = []
    for i in range(n):
        j = (i+1) % n
        for k in range(0, top, n):
            faces.extend([(k+i, k+j, k+j+n), (k+i, k+j+n, k+i+n)])
        if 0 < i < n-1:
            faces.extend([(0, j, i), (top, top+i, top+j)])
    return triangles(vertices, faces)


def bounds(mesh):
    return np.array(mesh.GetBounds()).reshape(3, 2).T


SOLVE_LIMIT = LIMITS["cells"]
EXPORT_LIMIT = LIMITS["export"]


class Grid:
    def __init__(self, meshes, positions, pitch, *, pad=3, limit=SOLVE_LIMIT):
        self.pitch = pitch
        limits = []
        for key, mesh in meshes.items():
            lo, hi = bounds(mesh)
            if key in ("tool", "sleeve"):
                lo = lo + positions.min(axis=0)
                hi = hi + positions.max(axis=0)
            limits.append([lo, hi])
        lo = np.floor(np.min(limits, axis=0)[0]/pitch)-pad
        hi = np.ceil(np.max(limits, axis=0)[1]/pitch)+pad
        if not np.isfinite([lo, hi]).all() or np.max(np.abs([lo, hi])) > 1e8:
            raise ValueError("Check geometry scale and coordinate offsets")
        self.lower = lo.astype(np.int64)
        self.shape = tuple(map(int, hi-lo))
        if math.prod(self.shape) > limit:
            hint = ("Use a coarser pitch or smaller workpiece for full STL export."
                    if positions is None else
                    "Select the moving window, reduce its margin or increase pitch.")
            raise ValueError(f"{math.prod(self.shape):,} cells exceed the {limit:,} limit. {hint}")

    @property
    def origin(self):
        return (self.lower+.5)*self.pitch

    def voxelize(self, mesh, offset=(0, 0, 0), *, allow_empty=False):
        stencil = vtk.vtkPolyDataToImageStencil()
        stencil.SetInputData(mesh)
        stencil.SetOutputOrigin(*(self.origin-np.array(offset)))
        stencil.SetOutputWholeExtent(*itertools.chain.from_iterable((0, n-1) for n in self.shape))
        stencil.SetOutputSpacing(*([self.pitch]*3))
        image = vtk.vtkImageStencilToImage()
        image.SetInputConnection(stencil.GetOutputPort())
        image.SetInsideValue(1)
        image.SetOutsideValue(0)
        image.SetOutputScalarTypeToUnsignedChar()
        image.Update()
        a = vtk_to_numpy(image.GetOutput().GetPointData().GetScalars())
        solid = a.reshape(self.shape, order="F").astype(bool, order="C")
        if not allow_empty and not solid.any():
            raise ValueError("Empty voxelization. Reduce pitch or check closed geometry.")
        return solid

    def surface(self, fill, *, allow_empty=False):
        image = vtk.vtkImageData()
        image.SetDimensions(*self.shape)
        image.SetOrigin(*self.origin)
        image.SetSpacing(*([self.pitch]*3))
        values = np.asarray(fill, dtype=np.float32, order="F")
        image.GetPointData().SetScalars(numpy_to_vtk(values.ravel(order="F")))
        mc = vtk.vtkMarchingCubes()
        mc.SetInputData(image)
        mc.SetValue(0, .5)
        mc.Update()
        obj = mc.GetOutput()
        if not allow_empty and not obj.GetNumberOfPolys():
            raise ValueError("Workpiece depleted below mesh isovalue")
        return obj


def packed(mesh, offset=(0, 0, 0)):
    """Little-endian positions and triangle indices for WebGL."""
    if not mesh.GetNumberOfPolys():
        return ["", ""]
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(mesh)
    normals.SetFeatureAngle(38)
    normals.SplittingOn()
    normals.Update()
    mesh = normals.GetOutput()
    v = vtk_to_numpy(mesh.GetPoints().GetData()).astype("<f4")
    v -= np.asarray(offset, dtype="<f4")
    idx = vtk_to_numpy(mesh.GetPolys().GetConnectivityArray()).astype("<u4")
    return [base64.b64encode(a.tobytes()).decode() for a in (v, idx)]


def stl(mesh):
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder)/"result.stl"
        writer = vtk.vtkSTLWriter()
        writer.SetInputData(mesh)
        writer.SetFileName(str(file))
        writer.SetFileTypeToBinary()
        writer.Write()
        return base64.b64encode(file.read_bytes()).decode()
