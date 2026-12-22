"""Shared textured tabletop geometry for Isaac Lab and the Mesa viewer."""
from dataclasses import dataclass
from functools import cache
import os
from pathlib import Path

import numpy as np
import trimesh


@dataclass(frozen=True)
class Prop:
    name: str
    xy: tuple[float, float]
    width: float  # longest dimension, metres
    yaw: float = 0.
    shape: str = 'glb'
    color: tuple[float, float, float] = (1., 1., 1.)


SCENES = {
    'lunch': (
        Prop('Mug', (.310, -.074), .082, 38),
        Prop('Tomato', (.215, -.078), .054),
        Prop('Can', (.127, -.066), .076, -155),
        Prop('Eggplant', (.350, .028), .094, -38),
    ),
    'shapes': (
        Prop('Block', (.309, -.045), .036, shape='box', color=(.91, .095, .075)),
        Prop('Ball', (.217, -.076), .046, shape='sphere', color=(.055, .36, .95)),
        Prop('Cylinder', (.132, -.084), .048, shape='cylinder', color=(.065, .69, .29)),
    ),
}
PROPS = SCENES[os.getenv('SO101_SCENE', 'lunch')]


@cache
def mesh(spec):
    d = spec.width
    if spec.shape == 'box':
        return trimesh.creation.box((d, d, d))
    if spec.shape == 'sphere':
        return trimesh.creation.icosphere(subdivisions=4, radius=d/2)
    if spec.shape == 'cylinder':
        return trimesh.creation.cylinder(radius=.019, height=d, sections=64)
    path = Path(__file__).parent / 'third_party' / 'tabletop' / (spec.name + '.glb')
    model = trimesh.load(path, force='mesh', process=False)
    model.apply_translation(-model.bounds.mean(axis=0))
    model.apply_scale(d / model.extents.max())
    # glTF uses Y up, Isaac uses Z up.
    model.apply_transform(trimesh.transformations.rotation_matrix(0 if spec.name == 'Can' else np.pi/2, [1, 0, 0]))
    model.apply_transform(trimesh.transformations.rotation_matrix(np.radians(spec.yaw), [0, 0, 1]))
    return model


def texture(spec):
    return mesh(spec).visual.material.baseColorTexture.convert('RGB')


def bind_texture(stage, geom, spec):
    from pxr import Sdf, UsdGeom, UsdShade, Vt
    # USD needs a file path for the glTF base-color texture.
    path = Path(os.environ['SO101_RUN']).resolve() / (spec.name + '.png')
    texture(spec).save(path, compress_level=1)
    uv = UsdGeom.PrimvarsAPI(geom).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray, 'vertex')
    uv.Set(Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(mesh(spec).visual.uv, dtype='f')))
    mat = UsdShade.Material.Define(stage, geom.GetPath().AppendChild('Material'))
    types = Sdf.ValueTypeNames

    def shader(name):
        node = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild(name))
        node.CreateIdAttr(name)
        return node

    read = shader('UsdPrimvarReader_float2')
    read.CreateInput('varname', types.String).Set('st')
    tex = shader('UsdUVTexture')
    tex.CreateInput('file', types.Asset).Set(Sdf.AssetPath(str(path)))
    tex.CreateInput('sourceColorSpace', types.Token).Set('sRGB')
    tex.CreateInput('st', types.Float2).ConnectToSource(read.CreateOutput('result', types.Float2))
    surface = shader('UsdPreviewSurface')
    surface.CreateInput('roughness', types.Float).Set(.42 if spec.name in ('Mug', 'Can') else .65)
    surface.CreateInput('diffuseColor', types.Color3f).ConnectToSource(tex.CreateOutput('rgb', types.Float3))
    mat.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput('surface', types.Token))
    UsdShade.MaterialBindingAPI.Apply(geom.GetPrim()).Bind(mat)


def spawn_objects():
    import isaaclab.sim as sim
    from isaaclab.assets import RigidObject, RigidObjectCfg
    import omni.usd
    from pxr import UsdGeom, UsdPhysics, Vt

    stage = omni.usd.get_context().get_stage()
    objects = []
    for spec in PROPS:
        model = mesh(spec)
        path = '/World/' + spec.name
        root = UsdGeom.Xform.Define(stage, path)
        pos = (*spec.xy, float(-model.bounds[0, 2]) + .001)
        root.AddTranslateOp().Set(pos)
        geom = UsdGeom.Mesh.Define(stage, path + '/Surface')
        geom.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(model.vertices, dtype='f')))
        geom.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(model.faces), 3, dtype='i')))
        geom.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(model.faces.ravel().astype('i')))
        geom.CreateSubdivisionSchemeAttr('none')
        if spec.shape == 'glb':
            geom.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(model.vertex_normals, dtype='f')))
            geom.SetNormalsInterpolation('vertex')
            bind_texture(stage, geom, spec)
        else:
            geom.CreateDisplayColorAttr([tuple(v**2.2 for v in spec.color)])
        UsdPhysics.MeshCollisionAPI.Apply(geom.GetPrim()).CreateApproximationAttr('convexHull')
        sim.define_collision_properties(path + '/Surface', sim.CollisionPropertiesCfg(
            contact_offset=.001, rest_offset=0.))
        sim.define_mass_properties(path, sim.MassPropertiesCfg(mass=.035))
        sim.define_rigid_body_properties(path, sim.RigidBodyPropertiesCfg(max_depenetration_velocity=.5))
        objects.append(RigidObject(RigidObjectCfg(
            prim_path=path, spawn=None, init_state=RigidObjectCfg.InitialStateCfg(pos=pos))))
    return objects
